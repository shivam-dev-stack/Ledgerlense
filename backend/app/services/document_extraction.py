import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document
from app.models.document_extraction import DocumentExtraction
from app.schemas.extraction import ExtractionStatus
from app.services.csv_extraction import parse_bank_statement_csv
from app.services.pdf_extraction import extract_invoice_pdf
from app.storage.local import DocumentStorage, StorageError

logger = logging.getLogger(__name__)


class ExtractionNotFoundError(Exception):
    pass


class UnsupportedExtractionDocumentError(Exception):
    pass


class InvalidExtractionTransitionError(Exception):
    pass


class ExtractionPersistenceError(Exception):
    pass


def _extract_content(
    document: Document,
    content: bytes,
    settings: Settings,
) -> tuple[ExtractionStatus, dict[str, Any], list[dict[str, Any]]]:
    if document.document_type == "invoice_pdf":
        result = extract_invoice_pdf(content, settings=settings)
        return (
            result["status"],
            result["raw_extraction"],
            result["validation_errors"],
        )
    if document.document_type == "bank_statement_csv":
        result = parse_bank_statement_csv(content)
        errors = result["validation_errors"]
        status: ExtractionStatus = (
            "failed" if not result["rows"] and errors else "partial" if errors else "completed"
        )
        return status, {
            "document_type": "bank_statement_csv",
            "column_mapping": result["column_mapping"],
            "rows": result["rows"],
        }, errors
    raise UnsupportedExtractionDocumentError


def _store_extraction_failure(
    document: Document,
    error_code: str,
    message: str,
) -> tuple[ExtractionStatus, dict[str, Any], list[dict[str, Any]]]:
    return (
        "failed",
        {
            "document_type": document.document_type,
            "storage_error_code": error_code,
        },
        [{"code": error_code, "message": message}],
    )


def extract_document(
    db: Session,
    *,
    document_id: UUID,
    storage: DocumentStorage,
    settings: Settings,
    force: bool = False,
) -> DocumentExtraction:
    try:
        document = db.scalar(
            select(Document)
            .where(Document.id == document_id)
            .with_for_update()
        )
    except SQLAlchemyError as exc:
        raise ExtractionPersistenceError from exc
    if document is None:
        raise ExtractionNotFoundError
    if document.document_type not in {"invoice_pdf", "bank_statement_csv"}:
        raise UnsupportedExtractionDocumentError
    if document.processing_status == "processing":
        raise InvalidExtractionTransitionError

    try:
        latest = db.scalar(
            select(DocumentExtraction)
            .where(DocumentExtraction.document_id == document_id)
            .order_by(DocumentExtraction.extraction_version.desc())
            .limit(1)
        )
    except SQLAlchemyError as exc:
        raise ExtractionPersistenceError from exc

    can_retry_awaiting_ai = (
        latest is not None
        and latest.extraction_status == "awaiting_ai"
        and settings.gemini_api_key is not None
    )
    if latest is not None and not force and not can_retry_awaiting_ai:
        return latest
    if document.processing_status not in {"uploaded", "queued", "completed", "failed"}:
        raise InvalidExtractionTransitionError
    if latest is None and document.processing_status in {"completed", "failed"} and not force:
        raise InvalidExtractionTransitionError

    version = latest.extraction_version + 1 if latest is not None else 1
    document.processing_status = "processing"
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise ExtractionPersistenceError from exc

    try:
        content = storage.load(document.storage_key)
    except StorageError as exc:
        status_value, raw_extraction, validation_errors = _store_extraction_failure(
            document,
            "stored_file_unavailable",
            "The original document could not be loaded from storage",
        )
        logger.warning("Stored document could not be loaded (%s)", type(exc).__name__)
    else:
        status_value, raw_extraction, validation_errors = _extract_content(
            document, content, settings
        )

    now = datetime.now(UTC)
    extraction = DocumentExtraction(
        id=uuid4(),
        document_id=document.id,
        extraction_version=version,
        extraction_status=status_value,
        raw_extraction=raw_extraction,
        validation_errors=validation_errors,
        extracted_at=now,
        created_at=now,
    )
    document.processing_status = (
        "completed" if status_value in {"completed", "partial"} else "failed"
    )
    try:
        db.add(extraction)
        db.commit()
        db.refresh(extraction)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Document extraction persistence failed")
        raise ExtractionPersistenceError from exc
    return extraction


def list_document_extractions(
    db: Session, *, document_id: UUID
) -> list[DocumentExtraction]:
    try:
        document_exists = db.scalar(
            select(Document.id).where(Document.id == document_id)
        )
        if document_exists is None:
            raise ExtractionNotFoundError
        return list(
            db.scalars(
                select(DocumentExtraction)
                .where(DocumentExtraction.document_id == document_id)
                .order_by(DocumentExtraction.extraction_version.desc())
            ).all()
        )
    except SQLAlchemyError as exc:
        raise ExtractionPersistenceError from exc
