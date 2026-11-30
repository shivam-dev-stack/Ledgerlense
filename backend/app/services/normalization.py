import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import pycountry
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.models import (
    BankTransaction,
    Document,
    DocumentExtraction,
    Invoice,
    InvoiceItem,
    Vendor,
)
from app.schemas.extraction import ExtractedTransactionRow, InvoiceExtraction
from app.schemas.financial import (
    DocumentNormalizationResult,
    NormalizationRowResult,
)

CENT = Decimal("0.01")
QUANTITY_SCALE = Decimal("0.0001")
LEGAL_SUFFIXES = (
    ("limited", "liability", "partnership"),
    ("limited", "liability", "company"),
    ("private", "limited"),
    ("private", "ltd"),
    ("pvt", "limited"),
    ("pvt", "ltd"),
    ("incorporated",),
    ("corporation",),
    ("company",),
    ("limited",),
    ("ltd",),
    ("inc",),
    ("corp",),
    ("llc",),
    ("llp",),
    ("plc",),
    ("co",),
)


class NormalizationNotFoundError(Exception):
    pass


class UnsupportedNormalizationDocumentError(Exception):
    pass


class InvalidNormalizationTransitionError(Exception):
    pass


class NormalizationPersistenceError(Exception):
    pass


def normalize_vendor_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    tokens = [
        token.strip(".,;:()[]{}")
        for token in normalized.split()
        if token.strip(".,;:()[]{}")
    ]
    while tokens:
        matched_suffix = next(
            (
                suffix
                for suffix in LEGAL_SUFFIXES
                if tuple(tokens[-len(suffix) :]) == suffix
            ),
            None,
        )
        if matched_suffix is None:
            break
        del tokens[-len(matched_suffix) :]
    key = " ".join(tokens)
    if not key:
        raise ValueError("Vendor name is empty after normalization")
    if len(key) > 255:
        raise ValueError("Normalized vendor name exceeds 255 characters")
    return key


def normalize_invoice_number(value: str) -> str:
    normalized = re.sub(r"\s+", " ", value).strip().upper()
    if not normalized:
        raise ValueError("Invoice number is empty")
    if len(normalized) > 255:
        raise ValueError("Invoice number exceeds 255 characters")
    return normalized


def normalize_currency(value: str) -> str:
    currency = value.strip().upper()
    if len(currency) != 3 or pycountry.currencies.get(alpha_3=currency) is None:
        raise ValueError("Currency must be a recognized ISO 4217 code")
    return currency


def _normalize_decimal(
    value: Decimal | None,
    *,
    field: str,
    scale: Decimal = CENT,
    max_integer_digits: int,
) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value < 0:
        raise ValueError(f"{field} must be a finite, non-negative amount")
    try:
        normalized = value.quantize(scale)
    except InvalidOperation as exc:
        raise ValueError(f"{field} exceeds the supported precision") from exc
    if normalized != value:
        raise ValueError(f"{field} has more precision than supported")
    if value != 0 and value.adjusted() >= max_integer_digits:
        raise ValueError(f"{field} exceeds the supported precision")
    return normalized


def _normalize_description(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = re.sub(r"\s+", " ", value).strip()
    if len(normalized) > 2000:
        raise ValueError("Transaction description exceeds 2000 characters")
    return normalized or None


def _normalize_reference(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = re.sub(r"\s+", " ", value).strip().upper()
    if len(normalized) > 255:
        raise ValueError("Reference number exceeds 255 characters")
    return normalized or None


def _required_invoice_fields(invoice: InvoiceExtraction) -> list[str]:
    required = (
        "invoice_number",
        "vendor_name",
        "invoice_date",
        "currency",
        "total_amount",
    )
    return [field for field in required if getattr(invoice, field) is None]


def _invoice_extraction(raw: dict[str, Any]) -> InvoiceExtraction:
    value = raw.get("validated_extraction")
    if not isinstance(value, dict):
        raise ValueError("No validated invoice extraction is available")
    try:
        return InvoiceExtraction.model_validate(value)
    except ValidationError as exc:
        raise ValueError("Validated invoice extraction has an invalid shape") from exc


def _existing_invoice(db: Session, extraction_id: UUID) -> Invoice | None:
    return db.scalar(
        select(Invoice)
        .options(selectinload(Invoice.vendor), selectinload(Invoice.items))
        .where(Invoice.extraction_id == extraction_id)
    )


def _duplicate_invoice_ids(
    db: Session,
    *,
    vendor_id: UUID,
    invoice_number: str,
    currency: str,
    excluding_id: UUID | None = None,
) -> list[UUID]:
    statement = select(Invoice.id).where(
        Invoice.vendor_id == vendor_id,
        Invoice.invoice_number == invoice_number,
        Invoice.currency == currency,
    )
    if excluding_id is not None:
        statement = statement.where(Invoice.id != excluding_id)
    return list(db.scalars(statement.order_by(Invoice.created_at, Invoice.id)).all())


def _get_or_create_vendor(
    db: Session, *, normalized_name: str, display_name: str
) -> Vendor:
    vendor = db.scalar(
        select(Vendor).where(Vendor.normalized_name == normalized_name)
    )
    if vendor is not None:
        return vendor

    candidate = Vendor(
        normalized_name=normalized_name,
        display_name=display_name,
    )
    try:
        with db.begin_nested():
            db.add(candidate)
            db.flush()
    except IntegrityError:
        vendor = db.scalar(
            select(Vendor).where(Vendor.normalized_name == normalized_name)
        )
        if vendor is None:
            raise
        return vendor
    return candidate


def _invoice_row(
    db: Session,
    *,
    document: Document,
    extraction: DocumentExtraction,
    settings: Settings,
) -> tuple[NormalizationRowResult, bool]:
    existing = _existing_invoice(db, extraction.id)
    if existing is not None:
        candidate_ids = _duplicate_invoice_ids(
            db,
            vendor_id=existing.vendor_id,
            invoice_number=existing.invoice_number,
            currency=existing.currency,
            excluding_id=existing.id,
        )
        return (
            NormalizationRowResult(
                canonical_record_id=existing.id,
                status="already_normalized",
                duplicate_invoice_ids=(
                    [*candidate_ids, existing.id] if candidate_ids else []
                ),
            ),
            False,
        )

    try:
        data = _invoice_extraction(extraction.raw_extraction)
    except ValueError as exc:
        return (
            NormalizationRowResult(status="skipped", errors=[str(exc)]),
            False,
        )

    missing = _required_invoice_fields(data)
    if missing:
        return (
            NormalizationRowResult(
                status="skipped",
                errors=[f"Required invoice field is missing: {field}" for field in missing],
            ),
            False,
        )

    errors: list[str] = []
    try:
        vendor_key = normalize_vendor_name(data.vendor_name or "")
        if len(data.vendor_name or "") > 255:
            raise ValueError("Vendor display name exceeds 255 characters")
    except ValueError as exc:
        errors.append(str(exc))
        vendor_key = ""
    try:
        invoice_number = normalize_invoice_number(data.invoice_number or "")
    except ValueError as exc:
        errors.append(str(exc))
        invoice_number = ""
    try:
        currency = normalize_currency(data.currency or "")
    except ValueError as exc:
        errors.append(str(exc))
        currency = ""

    monetary: dict[str, Decimal | None] = {}
    for field in ("subtotal", "tax_amount", "total_amount"):
        try:
            monetary[field] = _normalize_decimal(
                getattr(data, field),
                field=field,
                max_integer_digits=16,
            )
        except ValueError as exc:
            errors.append(str(exc))
            monetary[field] = None

    subtotal = monetary["subtotal"]
    tax_amount = monetary["tax_amount"]
    total_amount = monetary["total_amount"]
    if (
        subtotal is not None
        and tax_amount is not None
        and total_amount is not None
        and abs(subtotal + tax_amount - total_amount)
        > settings.invoice_total_tolerance
    ):
        errors.append(
            "Subtotal plus tax does not equal total within the configured tolerance"
        )

    item_values: list[dict[str, Decimal | str | None]] = []
    for index, item in enumerate(data.line_items, start=1):
        values: dict[str, Decimal | str | None] = {
            "description": (
                re.sub(r"\s+", " ", item.description).strip()
                if item.description
                else None
            )
        }
        for field in ("quantity", "unit_price", "tax_amount", "line_total"):
            try:
                values[field] = _normalize_decimal(
                    getattr(item, field),
                    field=f"line item {index} {field}",
                    scale=QUANTITY_SCALE if field == "quantity" else CENT,
                    max_integer_digits=14 if field == "quantity" else 16,
                )
            except ValueError as exc:
                errors.append(str(exc))
                values[field] = None
        if isinstance(values["description"], str) and len(values["description"]) > 1000:
            errors.append(f"Line item {index} description exceeds 1000 characters")
        item_values.append(values)

    if errors:
        return NormalizationRowResult(status="skipped", errors=errors), False

    vendor = _get_or_create_vendor(
        db,
        normalized_name=vendor_key,
        display_name=data.vendor_name or "",
    )
    existing_candidates = _duplicate_invoice_ids(
        db,
        vendor_id=vendor.id,
        invoice_number=invoice_number,
        currency=currency,
    )
    invoice = Invoice(
        vendor_id=vendor.id,
        invoice_number=invoice_number,
        invoice_date=data.invoice_date,
        due_date=data.due_date,
        currency=currency,
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=total_amount,
        source_document_id=document.id,
        extraction_id=extraction.id,
    )
    db.add(invoice)
    db.flush()
    for item in item_values:
        db.add(InvoiceItem(invoice_id=invoice.id, **item))
    duplicate_ids = [*existing_candidates, invoice.id]
    return (
        NormalizationRowResult(
            canonical_record_id=invoice.id,
            status="created",
            duplicate_invoice_ids=duplicate_ids if existing_candidates else [],
        ),
        True,
    )


def _transaction_results(
    db: Session,
    *,
    document: Document,
    extraction: DocumentExtraction,
) -> tuple[list[NormalizationRowResult], int, int]:
    raw_rows = extraction.raw_extraction.get("rows")
    if not isinstance(raw_rows, list):
        return (
            [
                NormalizationRowResult(
                    status="skipped",
                    errors=["CSV extraction rows are missing or malformed"],
                )
            ],
            0,
            1,
        )

    existing_rows = {
        row.source_row_number: row
        for row in db.scalars(
            select(BankTransaction).where(
                BankTransaction.extraction_id == extraction.id
            )
        ).all()
    }
    results: list[NormalizationRowResult] = []
    new_count = 0
    seen_row_numbers: set[int] = set()
    for raw_row in raw_rows:
        try:
            row = ExtractedTransactionRow.model_validate(raw_row)
        except ValidationError:
            results.append(
                NormalizationRowResult(
                    status="skipped",
                    errors=["Extracted transaction row has an invalid structure"],
                )
            )
            continue
        if row.source_row_number in seen_row_numbers:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    status="skipped",
                    errors=["CSV extraction contains a duplicate source row number"],
                )
            )
            continue
        seen_row_numbers.add(row.source_row_number)
        if row.source_row_number in existing_rows:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    canonical_record_id=existing_rows[row.source_row_number].id,
                    status="already_normalized",
                )
            )
            continue
        if row.status != "parsed":
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    status="skipped",
                    errors=row.errors or ["Extracted transaction row is invalid"],
                )
            )
            continue

        errors: list[str] = []
        if row.transaction_date is None:
            errors.append("Transaction date is missing")
        if row.direction is None:
            errors.append("Transaction direction is missing")
        if row.amount is None or row.amount <= 0:
            errors.append("Transaction amount must be positive")
        try:
            currency = normalize_currency(row.currency or "")
        except ValueError as exc:
            errors.append(str(exc))
            currency = ""
        try:
            amount = _normalize_decimal(
                row.amount,
                field="transaction amount",
                max_integer_digits=16,
            )
        except ValueError as exc:
            errors.append(str(exc))
            amount = None
        try:
            description = _normalize_description(row.description)
            reference = _normalize_reference(row.reference_number)
        except ValueError as exc:
            errors.append(str(exc))
            description = None
            reference = None

        if errors:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    status="skipped",
                    errors=errors,
                )
            )
            continue

        transaction = BankTransaction(
            transaction_date=row.transaction_date,
            description=description,
            reference_number=reference,
            direction=row.direction,
            amount=amount,
            currency=currency,
            source_document_id=document.id,
            extraction_id=extraction.id,
            source_row_number=row.source_row_number,
        )
        db.add(transaction)
        db.flush()
        results.append(
            NormalizationRowResult(
                source_row_number=row.source_row_number,
                canonical_record_id=transaction.id,
                status="created",
            )
        )
        new_count += 1

    return results, new_count, sum(result.status == "skipped" for result in results)


def _existing_transactions_result(
    db: Session,
    *,
    document: Document,
    extraction: DocumentExtraction,
) -> DocumentNormalizationResult | None:
    existing = list(
        db.scalars(
            select(BankTransaction)
            .where(BankTransaction.extraction_id == extraction.id)
            .order_by(BankTransaction.source_row_number)
        ).all()
    )
    if not existing:
        return None
    by_row = {item.source_row_number: item for item in existing}
    raw_rows = extraction.raw_extraction.get("rows", [])
    results: list[NormalizationRowResult] = []
    seen_row_numbers: set[int] = set()
    for raw_row in raw_rows if isinstance(raw_rows, list) else []:
        try:
            row = ExtractedTransactionRow.model_validate(raw_row)
        except ValidationError:
            results.append(
                NormalizationRowResult(
                    status="skipped",
                    errors=["Extracted transaction row has an invalid structure"],
                )
            )
            continue
        if row.source_row_number in seen_row_numbers:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    status="skipped",
                    errors=["CSV extraction contains a duplicate source row number"],
                )
            )
            continue
        seen_row_numbers.add(row.source_row_number)
        canonical = by_row.get(row.source_row_number)
        if canonical is not None:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    canonical_record_id=canonical.id,
                    status="already_normalized",
                )
            )
        else:
            results.append(
                NormalizationRowResult(
                    source_row_number=row.source_row_number,
                    status="skipped",
                    errors=row.errors or ["Extracted transaction row is invalid"],
                )
            )
    existing_count = sum(
        result.status == "already_normalized" for result in results
    )
    skipped_count = len(results) - existing_count
    return DocumentNormalizationResult(
        document_id=document.id,
        extraction_id=extraction.id,
        extraction_version=extraction.extraction_version,
        document_type=document.document_type,
        created_count=0,
        existing_count=existing_count,
        skipped_count=skipped_count,
        results=results,
    )


def normalize_document(
    db: Session,
    *,
    document_id: UUID,
    settings: Settings,
) -> DocumentNormalizationResult:
    try:
        document = db.get(Document, document_id)
        if document is None:
            raise NormalizationNotFoundError
        if document.document_type not in {"invoice_pdf", "bank_statement_csv"}:
            raise UnsupportedNormalizationDocumentError
        if document.processing_status != "completed":
            raise InvalidNormalizationTransitionError

        extraction = db.scalar(
            select(DocumentExtraction)
            .where(DocumentExtraction.document_id == document.id)
            .order_by(DocumentExtraction.extraction_version.desc())
            .limit(1)
        )
        if extraction is None or extraction.extraction_status not in {
            "completed",
            "partial",
        }:
            raise InvalidNormalizationTransitionError

        if document.document_type == "invoice_pdf":
            result, created = _invoice_row(
                db,
                document=document,
                extraction=extraction,
                settings=settings,
            )
            db.commit()
            return DocumentNormalizationResult(
                document_id=document.id,
                extraction_id=extraction.id,
                extraction_version=extraction.extraction_version,
                document_type=document.document_type,
                created_count=int(created),
                existing_count=int(result.status == "already_normalized"),
                skipped_count=int(result.status == "skipped"),
                results=[result],
            )

        results, created_count, skipped_count = _transaction_results(
            db,
            document=document,
            extraction=extraction,
        )
        db.commit()
        return DocumentNormalizationResult(
            document_id=document.id,
            extraction_id=extraction.id,
            extraction_version=extraction.extraction_version,
            document_type=document.document_type,
            created_count=created_count,
            existing_count=sum(
                result.status == "already_normalized" for result in results
            ),
            skipped_count=skipped_count,
            results=results,
        )
    except (
        NormalizationNotFoundError,
        UnsupportedNormalizationDocumentError,
        InvalidNormalizationTransitionError,
    ):
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        if "document" in locals() and "extraction" in locals():
            if document.document_type == "invoice_pdf":
                existing_invoice = _existing_invoice(db, extraction.id)
                if existing_invoice is not None:
                    duplicates = _duplicate_invoice_ids(
                        db,
                        vendor_id=existing_invoice.vendor_id,
                        invoice_number=existing_invoice.invoice_number,
                        currency=existing_invoice.currency,
                        excluding_id=existing_invoice.id,
                    )
                    row_result = NormalizationRowResult(
                        canonical_record_id=existing_invoice.id,
                        status="already_normalized",
                        duplicate_invoice_ids=(
                            [*duplicates, existing_invoice.id] if duplicates else []
                        ),
                    )
                    return DocumentNormalizationResult(
                        document_id=document.id,
                        extraction_id=extraction.id,
                        extraction_version=extraction.extraction_version,
                        document_type=document.document_type,
                        created_count=0,
                        existing_count=1,
                        skipped_count=0,
                        results=[row_result],
                    )
            else:
                existing_result = _existing_transactions_result(
                    db, document=document, extraction=extraction
                )
                if existing_result is not None:
                    return existing_result
        raise NormalizationPersistenceError from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise NormalizationPersistenceError from exc
