import hashlib
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.documents import get_document_storage
from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.storage.local import LocalFileStorage

VALID_PDF = (
    b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
)
VALID_CSV = b"Date,Description,Amount\n2026-11-30,Demo supplier,10.00\n"


@pytest.fixture
def document_storage(tmp_path: Path) -> Iterator[LocalFileStorage]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    storage = LocalFileStorage(tmp_path / "uploads")

    def override_get_db() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_document_storage] = lambda: storage
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(),
        clerk_user_id="clerk_test_user",
        email="tester@ledgerlens.test",
        first_name="Test",
        last_name="User",
        is_active=True,
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        max_upload_size_bytes=1024,
        upload_dir=storage._root,
    )
    try:
        yield storage
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@asynccontextmanager
async def _api_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client


async def _upload(
    client: httpx.AsyncClient,
    filename: str,
    content: bytes,
    mime_type: str,
) -> httpx.Response:
    return await client.post(
        "/api/v1/documents/upload",
        files={"file": (filename, content, mime_type)},
    )


@pytest.mark.anyio
async def test_upload_pdf_hashes_and_safely_stores_traversal_filename(
    document_storage: LocalFileStorage,
) -> None:
    async with _api_client() as client:
        response = await _upload(
            client,
            "../../outside.pdf",
            VALID_PDF,
            "application/pdf",
        )

    assert response.status_code == 201
    document = response.json()
    assert document["original_filename"] == "outside.pdf"
    assert document["document_type"] == "invoice_pdf"
    assert document["processing_status"] == "uploaded"
    assert document["sha256_hash"] == hashlib.sha256(VALID_PDF).hexdigest()
    assert document["file_size"] == len(VALID_PDF)
    assert "storage_key" not in document
    assert str(document_storage._root) not in response.text

    stored_files = list(document_storage._root.iterdir())
    assert len(stored_files) == 1
    assert stored_files[0].parent == document_storage._root
    assert stored_files[0].name != "../../outside.pdf"
    assert stored_files[0].read_bytes() == VALID_PDF


@pytest.mark.usefixtures("document_storage")
@pytest.mark.anyio
async def test_upload_csv_creates_document_metadata() -> None:
    async with _api_client() as client:
        response = await _upload(client, "statement.csv", VALID_CSV, "text/csv")

    assert response.status_code == 201
    assert response.json()["document_type"] == "bank_statement_csv"
    assert response.json()["mime_type"] == "text/csv"
    assert response.json()["sha256_hash"] == hashlib.sha256(VALID_CSV).hexdigest()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("filename", "content", "mime_type", "expected_status"),
    [
        ("notes.txt", b"not a supported document", "text/plain", 415),
        ("invoice.pdf", VALID_PDF, "image/png", 415),
        ("invoice.pdf", b"not a PDF file", "application/pdf", 422),
        ("invoice.pdf", b"%PDF-1.7\n%%EOF", "application/pdf", 422),
        ("statement.csv", b"\xff\xfe", "text/csv", 422),
    ],
)
async def test_upload_rejects_unsupported_or_malformed_files(
    document_storage: LocalFileStorage,
    filename: str,
    content: bytes,
    mime_type: str,
    expected_status: int,
) -> None:
    async with _api_client() as client:
        response = await _upload(client, filename, content, mime_type)

    assert response.status_code == expected_status
    assert not document_storage._root.exists() or not list(
        document_storage._root.iterdir()
    )


@pytest.mark.usefixtures("document_storage")
@pytest.mark.anyio
async def test_upload_rejects_empty_and_oversized_files() -> None:
    async with _api_client() as client:
        empty_response = await _upload(client, "empty.csv", b"", "text/csv")
        oversized_response = await _upload(
            client,
            "large.csv",
            b"x" * 1025,
            "text/csv",
        )

    assert empty_response.status_code == 422
    assert oversized_response.status_code == 413


@pytest.mark.anyio
async def test_duplicate_content_returns_existing_document_without_storing_again(
    document_storage: LocalFileStorage,
) -> None:
    async with _api_client() as client:
        first = await _upload(client, "first.pdf", VALID_PDF, "application/pdf")
        duplicate = await _upload(
            client, "renamed.pdf", VALID_PDF, "application/pdf"
        )
        listing = await client.get("/api/v1/documents")

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "duplicate_document"
    assert duplicate.json()["detail"]["document_id"] == first.json()["id"]
    assert len(list(document_storage._root.iterdir())) == 1
    assert listing.json()["total"] == 1


@pytest.mark.usefixtures("document_storage")
@pytest.mark.anyio
async def test_document_listing_pagination_and_retrieval() -> None:
    async with _api_client() as client:
        ids = []
        for amount in ("10.00", "11.00", "12.00"):
            content = (
                f"Date,Description,Amount\n2026-11-30,Demo,{amount}\n".encode()
            )
            uploaded = await _upload(
                client,
                f"statement-{amount}.csv",
                content,
                "text/csv",
            )
            assert uploaded.status_code == 201
            ids.append(uploaded.json()["id"])

        first_page = await client.get("/api/v1/documents?limit=2&offset=0")
        second_page = await client.get("/api/v1/documents?limit=2&offset=2")
        detail = await client.get(f"/api/v1/documents/{ids[0]}")
        invalid_limit = await client.get("/api/v1/documents?limit=101")
        invalid_offset = await client.get("/api/v1/documents?offset=-1")
        missing_document = await client.get(
            "/api/v1/documents/00000000-0000-0000-0000-000000000000"
        )

    assert first_page.status_code == 200
    assert first_page.json()["total"] == 3
    assert len(first_page.json()["items"]) == 2
    assert len(second_page.json()["items"]) == 1
    assert not (
        {item["id"] for item in first_page.json()["items"]}
        & {item["id"] for item in second_page.json()["items"]}
    )
    assert detail.status_code == 200
    assert detail.json()["id"] == ids[0]
    assert invalid_limit.status_code == 422
    assert invalid_offset.status_code == 422
    assert missing_document.status_code == 404


@pytest.mark.anyio
async def test_database_failure_removes_stored_file(
    document_storage: LocalFileStorage,
) -> None:
    class BrokenSession:
        def scalar(self, statement: object) -> None:
            assert statement is not None
            return None

        def add(self, instance: object) -> None:
            assert instance is not None

        def commit(self) -> None:
            raise SQLAlchemyError("private database connection detail")

        def rollback(self) -> None:
            return None

    def override_broken_db() -> Iterator[BrokenSession]:
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db
    async with _api_client() as client:
        response = await _upload(client, "invoice.pdf", VALID_PDF, "application/pdf")

    assert response.status_code == 503
    assert "private database connection detail" not in response.text
    assert not list(document_storage._root.iterdir())
