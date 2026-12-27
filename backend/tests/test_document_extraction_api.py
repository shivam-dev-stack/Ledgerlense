import json
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1.documents import get_document_storage
from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Document, User
from app.services import pdf_extraction
from app.storage.local import LocalFileStorage
from scripts.generate_synthetic_data import generate_dataset


@pytest.fixture(scope="module")
def synthetic_dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("document-extraction-api")
    generate_dataset(output, seed=605)
    return output


@pytest.fixture
def extraction_storage(tmp_path: Path) -> Iterator[LocalFileStorage]:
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
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        upload_dir=storage._root,
        max_upload_size_bytes=5 * 1024 * 1024,
        gemini_api_key=None,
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
    client: httpx.AsyncClient, filename: str, content: bytes, mime_type: str
) -> httpx.Response:
    return await client.post(
        "/api/v1/documents/upload",
        files={"file": (filename, content, mime_type)},
    )


@pytest.mark.usefixtures("extraction_storage")
@pytest.mark.anyio
async def test_csv_extraction_persists_results_and_preserves_history(
    synthetic_dataset: Path,
) -> None:
    content = (synthetic_dataset / "bank_statement.csv").read_bytes()
    async with _api_client() as client:
        uploaded = await _upload(client, "bank.csv", content, "text/csv")
        document_id = uploaded.json()["id"]
        first = await client.post(f"/api/v1/documents/{document_id}/extract")
        repeated = await client.post(f"/api/v1/documents/{document_id}/extract")
        history_after_repeat = await client.get(
            f"/api/v1/documents/{document_id}/extractions"
        )
        forced = await client.post(
            f"/api/v1/documents/{document_id}/extract?force=true"
        )
        history = await client.get(
            f"/api/v1/documents/{document_id}/extractions"
        )
        document = await client.get(f"/api/v1/documents/{document_id}")

    assert uploaded.status_code == 201
    assert first.status_code == repeated.status_code == forced.status_code == 200
    assert first.json()["extraction_status"] == "completed"
    assert first.json()["extraction_version"] == 1
    assert first.json()["raw_extraction"]["rows"][0]["source_row_number"] == 2
    assert repeated.json()["id"] == first.json()["id"]
    assert len(history_after_repeat.json()) == 1
    assert forced.json()["extraction_version"] == 2
    assert [item["extraction_version"] for item in history.json()] == [2, 1]
    assert document.json()["processing_status"] == "completed"


@pytest.mark.usefixtures("extraction_storage")
@pytest.mark.anyio
async def test_pdf_without_gemini_preserves_text_and_marks_awaiting_ai(
    synthetic_dataset: Path,
) -> None:
    invoice_path = next((synthetic_dataset / "invoices").glob("*.pdf"))
    content = invoice_path.read_bytes()
    async with _api_client() as client:
        uploaded = await _upload(client, "invoice.pdf", content, "application/pdf")
        document_id = uploaded.json()["id"]
        extracted = await client.post(f"/api/v1/documents/{document_id}/extract")
        status_response = await client.get(f"/api/v1/documents/{document_id}")

    result = extracted.json()
    assert extracted.status_code == 200
    assert result["extraction_status"] == "awaiting_ai"
    assert result["raw_extraction"]["text_pages"][0]["text"]
    assert result["validation_errors"][0]["code"] == "missing_gemini_api_key"
    assert status_response.json()["processing_status"] == "failed"


@pytest.mark.usefixtures("extraction_storage")
@pytest.mark.anyio
async def test_extraction_endpoints_validate_document_existence() -> None:
    missing_id = "00000000-0000-0000-0000-000000000000"
    async with _api_client() as client:
        extract_response = await client.post(
            f"/api/v1/documents/{missing_id}/extract"
        )
        history_response = await client.get(
            f"/api/v1/documents/{missing_id}/extractions"
        )

    assert extract_response.status_code == 404
    assert history_response.status_code == 404
    assert history_response.json() == {"detail": "Document not found"}


@pytest.mark.usefixtures("extraction_storage")
@pytest.mark.anyio
async def test_csv_extraction_records_malformed_rows_and_status_partial() -> None:
    content = (
        b"Date,Description,Debit,Credit\n"
        b"bad-date,Conflicting,1,2\n"
        b"2026-11-30,Ragged,3\n"
    )
    async with _api_client() as client:
        uploaded = await _upload(client, "malformed.csv", content, "text/csv")
        document_id = uploaded.json()["id"]
        extracted = await client.post(f"/api/v1/documents/{document_id}/extract")

    result = extracted.json()
    assert result["extraction_status"] == "partial"
    assert [row["status"] for row in result["raw_extraction"]["rows"]] == [
        "invalid",
        "invalid",
    ]
    assert len(result["validation_errors"]) == 3


@pytest.mark.anyio
@pytest.mark.usefixtures("extraction_storage")
async def test_invalid_processing_transition_is_rejected(
    synthetic_dataset: Path,
) -> None:
    content = (synthetic_dataset / "bank_statement.csv").read_bytes()
    async with _api_client() as client:
        uploaded = await _upload(client, "bank.csv", content, "text/csv")
        document_id = uploaded.json()["id"]
        db_dependency = app.dependency_overrides[get_db]()
        db = next(db_dependency)
        document = db.get(Document, UUID(document_id))
        assert document is not None
        document.processing_status = "processing"
        db.commit()
        db.close()
        db_dependency.close()
        response = await client.post(
            f"/api/v1/documents/{document_id}/extract"
        )

    assert response.status_code == 409


@pytest.mark.usefixtures("extraction_storage")
@pytest.mark.anyio
async def test_extraction_response_is_json_serializable(
    synthetic_dataset: Path,
) -> None:
    content = (synthetic_dataset / "bank_statement.csv").read_bytes()
    async with _api_client() as client:
        uploaded = await _upload(client, "bank.csv", content, "text/csv")
        response = await client.post(
            f"/api/v1/documents/{uploaded.json()['id']}/extract"
        )

    assert response.status_code == 200
    assert json.loads(response.text)["raw_extraction"]["rows"][0]["amount"]


@pytest.mark.anyio
async def test_awaiting_ai_pdf_retries_without_force_once_gemini_is_available(
    extraction_storage: LocalFileStorage,
    synthetic_dataset: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    canonical = json.loads(
        (synthetic_dataset / "canonical_data.json").read_text(encoding="utf-8")
    )
    invoice = canonical["invoices"][0]
    pdf_path = synthetic_dataset / "invoices" / invoice["document_filename"]
    content = pdf_path.read_bytes()
    pages = pdf_extraction.extract_pdf_pages(content)
    page_text = " ".join(str(pages[0]["text"]).split())

    def fake_extract_invoice_json(*, pages: list[dict], settings: Settings) -> str:
        assert settings.gemini_api_key is not None
        return json.dumps(
            {
                "invoice_number": invoice["invoice_number"],
                "vendor_name": invoice["vendor_name"],
                "invoice_date": invoice["issue_date"],
                "due_date": invoice["due_date"],
                "currency": invoice["currency"],
                "subtotal": invoice["subtotal"],
                "tax_amount": invoice["tax_amount"],
                "total_amount": invoice["total_amount"],
                "purchase_order_number": None,
                "line_items": [],
                "field_evidence": [
                    {
                        "field_name": "invoice_number",
                        "page_number": 1,
                        "snippet": invoice["invoice_number"],
                    },
                    {
                        "field_name": "vendor_name",
                        "page_number": 1,
                        "snippet": invoice["vendor_name"],
                    },
                    {
                        "field_name": "invoice_date",
                        "page_number": 1,
                        "snippet": invoice["issue_date"],
                    },
                    {
                        "field_name": "due_date",
                        "page_number": 1,
                        "snippet": invoice["due_date"],
                    },
                    {
                        "field_name": "currency",
                        "page_number": 1,
                        "snippet": invoice["currency"],
                    },
                    {
                        "field_name": "subtotal",
                        "page_number": 1,
                        "snippet": invoice["subtotal"],
                    },
                    {
                        "field_name": "tax_amount",
                        "page_number": 1,
                        "snippet": invoice["tax_amount"],
                    },
                    {
                        "field_name": "total_amount",
                        "page_number": 1,
                        "snippet": f"Total due {invoice['currency']} {invoice['total_amount']}"
                        if f"Total due {invoice['currency']} {invoice['total_amount']}"
                        in page_text
                        else invoice["total_amount"],
                    },
                ],
            }
        )

    async with _api_client() as client:
        uploaded = await _upload(client, "invoice.pdf", content, "application/pdf")
        document_id = uploaded.json()["id"]
        first = await client.post(f"/api/v1/documents/{document_id}/extract")
        assert first.status_code == 200
        assert first.json()["extraction_status"] == "awaiting_ai"

        monkeypatch.setattr(
            pdf_extraction, "extract_invoice_json", fake_extract_invoice_json
        )
        app.dependency_overrides[get_settings] = lambda: Settings(
            postgres_db="test",
            postgres_user="test",
            postgres_password="test",
            upload_dir=extraction_storage._root,
            max_upload_size_bytes=5 * 1024 * 1024,
            gemini_api_key=SecretStr("test-key"),
        )
        retried = await client.post(f"/api/v1/documents/{document_id}/extract")
        document = await client.get(f"/api/v1/documents/{document_id}")

    assert retried.status_code == 200
    assert retried.json()["extraction_version"] == 2
    assert retried.json()["extraction_status"] == "completed"
    assert document.json()["processing_status"] == "completed"
