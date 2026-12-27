import hashlib
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Document, DocumentExtraction, Invoice, InvoiceItem, User, Vendor


@pytest.fixture
def api_database(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def disable_pysqlite_implicit_transactions(connection, _) -> None:
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def do_begin(connection) -> None:
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db() -> Iterator[Session]:
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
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
        upload_dir=tmp_path / "uploads",
    )
    try:
        yield factory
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


def _insert_extraction(
    factory: sessionmaker[Session],
    *,
    document_type: str,
    raw: dict,
) -> Document:
    document_id = uuid4()
    document = Document(
        id=document_id,
        original_filename="source.pdf" if document_type == "invoice_pdf" else "source.csv",
        storage_key=document_id.hex,
        document_type=document_type,
        file_size=20,
        mime_type="application/pdf" if document_type == "invoice_pdf" else "text/csv",
        sha256_hash=hashlib.sha256(document_id.bytes).hexdigest(),
        processing_status="completed",
    )
    with factory() as db:
        db.add(document)
        db.flush()
        db.add(
            DocumentExtraction(
                document_id=document.id,
                extraction_version=1,
                extraction_status="completed",
                raw_extraction=raw,
                validation_errors=[],
                extracted_at=datetime.now(UTC),
            )
        )
        db.commit()
    return document


@pytest.mark.anyio
async def test_normalization_and_canonical_read_apis(
    api_database: sessionmaker[Session],
) -> None:
    invoice = _insert_extraction(
        api_database,
        document_type="invoice_pdf",
        raw={
            "validated_extraction": {
                "invoice_number": " AP-1 ",
                "vendor_name": "Acme Pvt Ltd",
                "invoice_date": "2026-03-10",
                "due_date": None,
                "currency": "INR",
                "subtotal": "40.00",
                "tax_amount": "4.00",
                "total_amount": "44.00",
                "line_items": [],
                "field_evidence": [],
            }
        },
    )
    second_invoice = _insert_extraction(
        api_database,
        document_type="invoice_pdf",
        raw={
            "validated_extraction": {
                "invoice_number": "AP-2",
                "vendor_name": "Another Supplier Ltd",
                "invoice_date": "2026-03-12",
                "due_date": None,
                "currency": "INR",
                "subtotal": "20.00",
                "tax_amount": "2.00",
                "total_amount": "22.00",
                "line_items": [],
                "field_evidence": [],
            }
        },
    )
    statement = _insert_extraction(
        api_database,
        document_type="bank_statement_csv",
        raw={
            "document_type": "bank_statement_csv",
            "column_mapping": {},
            "rows": [
                {
                    "source_row_number": 2,
                    "source_values": {},
                    "source_cells": [],
                    "transaction_date": "2026-03-11",
                    "description": "Invoice payment",
                    "reference_number": "REF-1",
                    "direction": "debit",
                    "amount": "44.00",
                    "currency": "INR",
                    "status": "parsed",
                    "errors": [],
                },
                {
                    "source_row_number": 3,
                    "source_values": {},
                    "source_cells": [],
                    "transaction_date": "2026-03-12",
                    "description": "Refund",
                    "reference_number": "REF-2",
                    "direction": "credit",
                    "amount": "4.00",
                    "currency": "INR",
                    "status": "parsed",
                    "errors": [],
                },
            ],
        },
    )

    async with _api_client() as client:
        invoice_normalized = await client.post(
            f"/api/v1/documents/{invoice.id}/normalize"
        )
        second_invoice_normalized = await client.post(
            f"/api/v1/documents/{second_invoice.id}/normalize"
        )
        statement_normalized = await client.post(
            f"/api/v1/documents/{statement.id}/normalize"
        )
        invoice_page = await client.get(
            "/api/v1/invoices?limit=1&offset=0&currency=inr"
        )
        invoice_detail = await client.get(
            f"/api/v1/invoices/{invoice_normalized.json()['results'][0]['canonical_record_id']}"
        )
        vendor_page = await client.get("/api/v1/vendors?limit=1")
        transaction_page = await client.get(
            "/api/v1/transactions?direction=credit&limit=1"
        )
        transaction_offset_page = await client.get(
            "/api/v1/transactions?limit=1&offset=1"
        )
        transaction_detail = await client.get(
            f"/api/v1/transactions/{transaction_page.json()['items'][0]['id']}"
        )
        not_found = await client.get(
            "/api/v1/invoices/00000000-0000-0000-0000-000000000000"
        )

    assert invoice_normalized.status_code == 200
    assert invoice_normalized.json()["created_count"] == 1
    assert second_invoice_normalized.json()["created_count"] == 1
    assert statement_normalized.status_code == 200
    assert statement_normalized.json()["created_count"] == 2
    assert invoice_page.status_code == 200
    assert invoice_page.json()["total"] == 2
    assert len(invoice_page.json()["items"]) == 1
    assert invoice_page.json()["items"][0]["invoice_number"] == "AP-2"
    assert invoice_detail.json()["vendor"]["display_name"] == "Acme Pvt Ltd"
    assert vendor_page.json()["total"] == 2
    assert transaction_page.json()["total"] == 1
    assert transaction_page.json()["items"][0]["direction"] == "credit"
    assert transaction_detail.json()["source_row_number"] == 3
    assert transaction_offset_page.json()["total"] == 2
    assert len(transaction_offset_page.json()["items"]) == 1
    assert transaction_offset_page.json()["items"][0]["direction"] == "debit"
    assert not_found.status_code == 404


@pytest.mark.usefixtures("api_database")
@pytest.mark.anyio
async def test_canonical_api_rejects_invalid_filters_and_extraction_status() -> None:
    async with _api_client() as client:
        bad_currency = await client.get("/api/v1/invoices?currency=ZZZ")
        bad_dates = await client.get(
            "/api/v1/transactions?date_from=2026-03-20&date_to=2026-03-10"
        )
        missing_document = await client.post(
            "/api/v1/documents/00000000-0000-0000-0000-000000000000/normalize"
        )

    assert bad_currency.status_code == 422
    assert bad_dates.status_code == 422
    assert missing_document.status_code == 404


@pytest.mark.anyio
async def test_invoice_normalization_api_handles_line_items_duplicates_and_source_filter(
    api_database: sessionmaker[Session],
) -> None:
    document = _insert_extraction(
        api_database,
        document_type="invoice_pdf",
        raw={
            "validated_extraction": {
                "invoice_number": "INV-900",
                "vendor_name": "Northline Tools Pvt Ltd",
                "invoice_date": "2026-03-15",
                "due_date": "2026-04-15",
                "currency": "INR",
                "subtotal": "12500.50",
                "tax_amount": "2250.09",
                "total_amount": "14750.59",
                "line_items": [
                    {
                        "description": "Precision caliper",
                        "quantity": "2.5000",
                        "unit_price": "5000.20",
                        "tax_amount": "2250.09",
                        "line_total": "14750.59",
                    }
                ],
                "field_evidence": [],
            }
        },
    )

    async with _api_client() as client:
        first = await client.post(f"/api/v1/documents/{document.id}/normalize")
        second = await client.post(f"/api/v1/documents/{document.id}/normalize")
        filtered = await client.get(
            f"/api/v1/invoices?source_document_id={document.id}"
        )

    assert first.status_code == 200
    assert first.json()["created_count"] == 1
    assert first.json()["extraction_version"] == 1
    assert first.json()["results"][0]["status"] == "created"
    invoice_id = first.json()["results"][0]["canonical_record_id"]

    assert second.status_code == 200
    assert second.json()["created_count"] == 0
    assert second.json()["existing_count"] == 1
    assert second.json()["results"][0]["status"] == "already_normalized"
    assert second.json()["results"][0]["canonical_record_id"] == invoice_id

    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    item = filtered.json()["items"][0]
    assert item["id"] == invoice_id
    assert item["source_document_id"] == str(document.id)
    assert item["total_amount"] == "14750.59"
    assert item["items"][0]["quantity"] == "2.5000"
    assert item["items"][0]["unit_price"] == "5000.20"


@pytest.mark.anyio
async def test_invoice_normalization_api_skips_invalid_data_and_rejects_unextracted_documents(
    api_database: sessionmaker[Session],
) -> None:
    unextracted_id = uuid4()
    with api_database() as db:
        db.add(
            Document(
                id=unextracted_id,
                original_filename="unextracted.pdf",
                storage_key=unextracted_id.hex,
                document_type="invoice_pdf",
                file_size=20,
                mime_type="application/pdf",
                sha256_hash=hashlib.sha256(unextracted_id.bytes).hexdigest(),
                processing_status="uploaded",
            )
        )
        db.commit()

    invalid_doc = _insert_extraction(
        api_database,
        document_type="invoice_pdf",
        raw={
            "validated_extraction": {
                "invoice_number": None,
                "vendor_name": "Missing Number Co",
                "invoice_date": "2026-03-15",
                "due_date": None,
                "currency": "INR",
                "subtotal": "100.00",
                "tax_amount": "18.00",
                "total_amount": "118.00",
                "line_items": [],
                "field_evidence": [],
            }
        },
    )

    async with _api_client() as client:
        unextracted_resp = await client.post(
            f"/api/v1/documents/{unextracted_id}/normalize"
        )
        invalid_resp = await client.post(
            f"/api/v1/documents/{invalid_doc.id}/normalize"
        )
        invoices_resp = await client.get(
            f"/api/v1/invoices?source_document_id={invalid_doc.id}"
        )

    assert unextracted_resp.status_code == 409
    assert invalid_resp.status_code == 200
    assert invalid_resp.json()["created_count"] == 0
    assert invalid_resp.json()["skipped_count"] == 1
    assert invalid_resp.json()["results"][0]["status"] == "skipped"
    assert invalid_resp.json()["results"][0]["errors"]
    assert invoices_resp.json()["total"] == 0


@pytest.mark.anyio
async def test_invoice_normalization_api_rolls_back_on_persistence_failure(
    api_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = _insert_extraction(
        api_database,
        document_type="invoice_pdf",
        raw={
            "validated_extraction": {
                "invoice_number": "INV-ROLLBACK",
                "vendor_name": "Rollback Vendor Ltd",
                "invoice_date": "2026-03-15",
                "due_date": None,
                "currency": "INR",
                "subtotal": "50.00",
                "tax_amount": "5.00",
                "total_amount": "55.00",
                "line_items": [
                    {
                        "description": "Item",
                        "quantity": "1",
                        "unit_price": "50.00",
                        "tax_amount": "5.00",
                        "line_total": "55.00",
                    }
                ],
                "field_evidence": [],
            }
        },
    )

    from app.services import normalization as normalization_service

    def failing_item(*_args: object, **_kwargs: object) -> object:
        raise SQLAlchemyError("simulated item creation failure")

    monkeypatch.setattr(normalization_service, "InvoiceItem", failing_item)

    async with _api_client() as client:
        response = await client.post(f"/api/v1/documents/{document.id}/normalize")

    assert response.status_code == 503
    with api_database() as db:
        assert db.scalar(select(func.count()).select_from(Vendor)) == 0
        assert db.scalar(select(func.count()).select_from(Invoice)) == 0
        assert db.scalar(select(func.count()).select_from(InvoiceItem)) == 0
