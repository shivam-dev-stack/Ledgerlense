import hashlib
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.db.base import Base
from app.models import (
    BankTransaction,
    Document,
    DocumentExtraction,
    Invoice,
    InvoiceItem,
    Vendor,
)
from app.services.csv_extraction import parse_bank_statement_csv
from app.services.normalization import (
    InvalidNormalizationTransitionError,
    NormalizationPersistenceError,
    normalize_document,
    normalize_currency,
    normalize_invoice_number,
    normalize_vendor_name,
)
from scripts.generate_synthetic_data import generate_dataset


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _) -> None:
        connection.isolation_level = None
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    @event.listens_for(engine, "begin")
    def do_begin(connection) -> None:
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def _settings(**overrides: object) -> Settings:
    return Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        **overrides,
    )


def _document(
    db: Session,
    *,
    document_type: str = "invoice_pdf",
    document_id: UUID | None = None,
) -> Document:
    value = document_id or uuid4()
    document = Document(
        id=value,
        original_filename=f"{value}.pdf",
        storage_key=value.hex,
        document_type=document_type,
        file_size=10,
        mime_type="application/pdf" if document_type == "invoice_pdf" else "text/csv",
        sha256_hash=hashlib.sha256(value.bytes).hexdigest(),
        processing_status="completed",
    )
    db.add(document)
    db.flush()
    return document


def _extraction(
    db: Session,
    document: Document,
    *,
    version: int = 1,
    status: str = "completed",
    raw: dict | None = None,
) -> DocumentExtraction:
    extraction = DocumentExtraction(
        document_id=document.id,
        extraction_version=version,
        extraction_status=status,
        raw_extraction=raw or {"validated_extraction": _invoice_data()},
        validation_errors=[],
        extracted_at=datetime.now(UTC),
    )
    db.add(extraction)
    db.flush()
    return extraction


def _invoice_data(**overrides: object) -> dict:
    return {
        "invoice_number": " inv  001 ",
        "vendor_name": "ACME Pvt. Ltd.",
        "invoice_date": "2026-03-10",
        "due_date": "2026-04-10",
        "currency": "inr",
        "subtotal": "100.00",
        "tax_amount": "10.00",
        "total_amount": "110.00",
        "line_items": [
            {
                "description": "Widget",
                "quantity": "2",
                "unit_price": "50",
                "tax_amount": "10",
                "line_total": "110",
            }
        ],
        "field_evidence": [],
        **overrides,
    }


def _csv_data(rows: list[dict]) -> dict:
    return {"document_type": "bank_statement_csv", "column_mapping": {}, "rows": rows}


def _csv_row(
    source_row_number: int,
    *,
    direction: str = "debit",
    amount: str = "25.50",
    currency: str | None = "INR",
    status: str = "parsed",
    errors: list[str] | None = None,
) -> dict:
    return {
        "source_row_number": source_row_number,
        "source_values": {},
        "source_cells": [],
        "transaction_date": "2026-03-10",
        "description": "  supplier   payment ",
        "reference_number": " ref 123 ",
        "direction": direction,
        "amount": amount,
        "currency": currency,
        "status": status,
        "errors": errors or [],
    }


def test_vendor_and_invoice_identifiers_normalize_exactly() -> None:
    names = (
        "ACME Pvt. Ltd.",
        "ACME PRIVATE LIMITED",
        "Acme Pvt Ltd",
    )

    assert {normalize_vendor_name(value) for value in names} == {"acme"}
    assert normalize_vendor_name("ACME SERVICES PVT LTD") == "acme services"
    assert normalize_vendor_name("Acme Logistics Ltd") == "acme logistics"
    assert normalize_invoice_number("  inv \t001 ") == "INV 001"
    assert normalize_currency(" inr ") == "INR"
    with pytest.raises(ValueError, match="ISO 4217"):
        normalize_currency("ZZZ")


def test_invoice_normalization_persists_decimal_provenance_and_is_idempotent(
    db: Session,
) -> None:
    document = _document(db)
    extraction = _extraction(db, document)

    first = normalize_document(db, document_id=document.id, settings=_settings())
    second = normalize_document(db, document_id=document.id, settings=_settings())
    invoice = db.scalar(select(Invoice))
    item = db.scalar(select(InvoiceItem))

    assert first.created_count == 1
    assert first.results[0].status == "created"
    assert second.existing_count == 1
    assert second.results[0].canonical_record_id == first.results[0].canonical_record_id
    assert invoice is not None
    assert invoice.invoice_number == "INV 001"
    assert invoice.invoice_date == date(2026, 3, 10)
    assert invoice.currency == "INR"
    assert invoice.total_amount == Decimal("110.00")
    assert invoice.source_document_id == document.id
    assert invoice.extraction_id == extraction.id
    assert item is not None
    assert item.tax_amount == Decimal("10.00")
    assert db.scalar(select(func.count()).select_from(Vendor)) == 1
    assert db.scalar(select(func.count()).select_from(Invoice)) == 1


def test_invoice_amount_tolerance_and_missing_subtotal_are_handled(
    db: Session,
) -> None:
    accepted_doc = _document(db)
    _extraction(
        db,
        accepted_doc,
        raw={
            "validated_extraction": _invoice_data(
                subtotal="100.00",
                tax_amount="10.00",
                total_amount="110.01",
            )
        },
    )
    accepted = normalize_document(
        db,
        document_id=accepted_doc.id,
        settings=_settings(invoice_total_tolerance=Decimal("0.01")),
    )

    missing_doc = _document(db)
    _extraction(
        db,
        missing_doc,
        raw={
            "validated_extraction": _invoice_data(
                subtotal=None,
                tax_amount=None,
                invoice_number="INV-OPTIONAL",
            )
        },
    )
    missing = normalize_document(
        db, document_id=missing_doc.id, settings=_settings()
    )

    assert accepted.created_count == 1
    assert missing.created_count == 1
    assert db.scalar(
        select(Invoice).where(Invoice.source_document_id == missing_doc.id)
    ).subtotal is None


def test_invalid_invoice_totals_and_precision_are_not_persisted(db: Session) -> None:
    document = _document(db)
    _extraction(
        db,
        document,
        raw={
            "validated_extraction": _invoice_data(
                subtotal="100.00",
                tax_amount="10.00",
                total_amount="110.03",
            )
        },
    )
    result = normalize_document(db, document_id=document.id, settings=_settings())

    assert result.skipped_count == 1
    assert "tolerance" in result.results[0].errors[0]
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0

    precision_doc = _document(db)
    _extraction(
        db,
        precision_doc,
        raw={
            "validated_extraction": _invoice_data(
                invoice_number="INV-PRECISION",
                total_amount="110.001",
            )
        },
    )
    precision_result = normalize_document(
        db, document_id=precision_doc.id, settings=_settings()
    )
    assert precision_result.skipped_count == 1
    assert any("precision" in error for error in precision_result.results[0].errors)


def test_invoice_without_required_fields_is_not_persisted(db: Session) -> None:
    document = _document(db)
    _extraction(
        db,
        document,
        raw={
            "validated_extraction": _invoice_data(
                invoice_number=None,
                vendor_name=None,
            )
        },
    )
    result = normalize_document(db, document_id=document.id, settings=_settings())

    assert result.skipped_count == 1
    assert len(result.results[0].errors) == 2
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0
    assert db.scalar(select(func.count()).select_from(Vendor)) == 0


def test_exact_duplicate_invoice_is_flagged_not_merged(db: Session) -> None:
    first_doc = _document(db)
    _extraction(db, first_doc)
    first = normalize_document(db, document_id=first_doc.id, settings=_settings())
    second_doc = _document(db)
    _extraction(
        db,
        second_doc,
        raw={
            "validated_extraction": _invoice_data(
                vendor_name="ACME PRIVATE LIMITED"
            )
        },
    )
    second = normalize_document(db, document_id=second_doc.id, settings=_settings())

    assert first.created_count == second.created_count == 1
    assert len(second.results[0].duplicate_invoice_ids) == 2
    assert db.scalar(select(func.count()).select_from(Vendor)) == 1
    assert db.scalar(select(func.count()).select_from(Invoice)) == 2


def test_new_extraction_version_preserves_previous_canonical_invoice(
    db: Session,
) -> None:
    document = _document(db)
    first_extraction = _extraction(db, document)
    first = normalize_document(db, document_id=document.id, settings=_settings())
    second_extraction = _extraction(
        db,
        document,
        version=2,
        raw={
            "validated_extraction": _invoice_data(
                total_amount="111.00",
                tax_amount="11.00",
            )
        },
    )
    second = normalize_document(db, document_id=document.id, settings=_settings())

    invoices = list(
        db.scalars(
            select(Invoice).order_by(Invoice.created_at, Invoice.extraction_id)
        ).all()
    )
    assert first.created_count == second.created_count == 1
    assert len(invoices) == 2
    assert {invoice.extraction_id for invoice in invoices} == {
        first_extraction.id,
        second_extraction.id,
    }
    assert {invoice.total_amount for invoice in invoices} == {
        Decimal("110.00"),
        Decimal("111.00"),
    }


def test_csv_normalization_preserves_direction_row_and_retry_identity(
    db: Session,
) -> None:
    document = _document(db, document_type="bank_statement_csv")
    extraction = _extraction(
        db,
        document,
        status="partial",
        raw={
            **_csv_data(
                [
                    _csv_row(2, direction="debit"),
                    _csv_row(3, direction="credit", amount="80.00"),
                    _csv_row(4, status="invalid", errors=["invalid date"]),
                ]
            )
        },
    )
    first = normalize_document(db, document_id=document.id, settings=_settings())
    second = normalize_document(db, document_id=document.id, settings=_settings())
    transactions = list(
        db.scalars(
            select(BankTransaction).order_by(BankTransaction.source_row_number)
        ).all()
    )

    assert first.created_count == 2
    assert first.skipped_count == 1
    assert second.existing_count == 2
    assert [row.direction for row in transactions] == ["debit", "credit"]
    assert all(row.amount > 0 for row in transactions)
    assert transactions[0].amount == Decimal("25.50")
    assert transactions[0].description == "supplier payment"
    assert transactions[0].reference_number == "REF 123"
    assert transactions[0].source_row_number == 2
    assert transactions[0].source_document_id == document.id
    assert transactions[0].extraction_id == extraction.id
    assert db.scalar(select(func.count()).select_from(BankTransaction)) == 2


def test_csv_rejects_bad_currency_and_amount_precision(db: Session) -> None:
    document = _document(db, document_type="bank_statement_csv")
    _extraction(
        db,
        document,
        raw=_csv_data(
            [
                _csv_row(2, currency="ZZZ"),
                _csv_row(3, amount="10.001"),
            ]
        ),
    )
    result = normalize_document(db, document_id=document.id, settings=_settings())

    assert result.created_count == 0
    assert result.skipped_count == 2
    assert any("ISO 4217" in error for error in result.results[0].errors)
    assert any("precision" in error for error in result.results[1].errors)
    assert db.scalar(select(func.count()).select_from(BankTransaction)) == 0


def test_csv_duplicate_source_rows_are_reported_without_duplicate_records(
    db: Session,
) -> None:
    document = _document(db, document_type="bank_statement_csv")
    _extraction(
        db,
        document,
        raw=_csv_data([_csv_row(2), _csv_row(2, amount="30.00")]),
    )
    result = normalize_document(db, document_id=document.id, settings=_settings())

    assert result.created_count == 1
    assert result.skipped_count == 1
    assert "duplicate source row" in result.results[1].errors[0]
    assert db.scalar(select(func.count()).select_from(BankTransaction)) == 1


def test_generated_synthetic_statement_normalizes_all_valid_rows(
    db: Session,
    tmp_path: Path,
) -> None:
    generate_dataset(tmp_path, seed=605)
    parsed = parse_bank_statement_csv(
        (tmp_path / "bank_statement.csv").read_bytes()
    )
    document = _document(db, document_type="bank_statement_csv")
    extraction_status = "partial" if parsed["validation_errors"] else "completed"
    _extraction(
        db,
        document,
        status=extraction_status,
        raw={
            "document_type": "bank_statement_csv",
            "column_mapping": parsed["column_mapping"],
            "rows": parsed["rows"],
        },
    )

    result = normalize_document(db, document_id=document.id, settings=_settings())

    assert len(parsed["rows"]) == 200
    assert result.created_count == 200
    assert result.skipped_count == 0
    assert db.scalar(select(func.count()).select_from(BankTransaction)) == 200


def test_database_unique_constraint_blocks_duplicate_extraction_row(
    db: Session,
) -> None:
    document = _document(db, document_type="bank_statement_csv")
    extraction = _extraction(
        db,
        document,
        raw=_csv_data([_csv_row(2)]),
    )
    normalize_document(db, document_id=document.id, settings=_settings())
    duplicate = BankTransaction(
        transaction_date=date(2026, 3, 10),
        direction="debit",
        amount=Decimal("25.50"),
        currency="INR",
        source_document_id=document.id,
        extraction_id=extraction.id,
        source_row_number=2,
    )
    db.add(duplicate)

    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_normalization_rejects_document_outside_completed_state(db: Session) -> None:
    document = _document(db)
    document.processing_status = "processing"
    _extraction(db, document)

    with pytest.raises(InvalidNormalizationTransitionError):
        normalize_document(db, document_id=document.id, settings=_settings())

    failed_document = _document(db)
    failed_document.processing_status = "failed"
    _extraction(db, failed_document, status="failed")
    with pytest.raises(InvalidNormalizationTransitionError):
        normalize_document(
            db, document_id=failed_document.id, settings=_settings()
        )


def test_normalization_rolls_back_vendor_invoice_and_items_on_failure(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = _document(db)
    _extraction(db, document)
    db.commit()

    def failing_commit() -> None:
        raise SQLAlchemyError("simulated commit failure")

    monkeypatch.setattr(db, "commit", failing_commit)

    with pytest.raises(NormalizationPersistenceError):
        normalize_document(db, document_id=document.id, settings=_settings())

    monkeypatch.undo()
    assert db.scalar(select(func.count()).select_from(Vendor)) == 0
    assert db.scalar(select(func.count()).select_from(Invoice)) == 0
    assert db.scalar(select(func.count()).select_from(InvoiceItem)) == 0
