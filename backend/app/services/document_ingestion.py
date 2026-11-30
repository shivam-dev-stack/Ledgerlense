import csv
import hashlib
import io
import logging
from datetime import UTC, datetime
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.document import Document
from app.storage.local import DocumentStorage, StorageError

logger = logging.getLogger(__name__)

PDF_MIME_TYPES = {"application/pdf"}
CSV_MIME_TYPES = {
    "application/csv",
    "application/vnd.ms-excel",
    "text/csv",
    "text/plain",
}


class UnsupportedDocumentError(ValueError):
    pass


class InvalidDocumentError(ValueError):
    pass


class DuplicateDocumentError(Exception):
    def __init__(self, document_id: UUID) -> None:
        self.document_id = document_id
        super().__init__("Document content has already been uploaded")


class DocumentPersistenceError(Exception):
    pass


def _validate_upload(
    filename: str | None,
    content_type: str | None,
    content: bytes,
) -> tuple[str, str, str]:
    if not filename or "\x00" in filename:
        raise InvalidDocumentError("A valid filename is required")
    original_filename = PurePosixPath(filename.replace("\\", "/")).name
    if not original_filename or original_filename in {".", ".."}:
        raise InvalidDocumentError("A valid filename is required")
    if len(original_filename) > 255:
        raise InvalidDocumentError("Filename must be 255 characters or fewer")

    suffix = PurePosixPath(original_filename).suffix.lower()
    mime_type = (content_type or "").split(";", 1)[0].strip().lower()
    if suffix == ".pdf":
        if mime_type not in PDF_MIME_TYPES:
            raise UnsupportedDocumentError("PDF files must use application/pdf")
        document_type = "invoice_pdf"
    elif suffix == ".csv":
        if mime_type not in CSV_MIME_TYPES:
            raise UnsupportedDocumentError("Unsupported MIME type for a CSV file")
        document_type = "bank_statement_csv"
    else:
        raise UnsupportedDocumentError(
            "Only PDF invoices and CSV bank statements are supported"
        )

    if not content:
        raise InvalidDocumentError("Uploaded file is empty")
    if suffix == ".pdf":
        if (
            len(content) < 32
            or not content.startswith(b"%PDF-")
            or b" obj" not in content
            or b"endobj" not in content
            or b"%%EOF" not in content[-2048:]
        ):
            raise InvalidDocumentError("File does not have a valid PDF structure")
    else:
        try:
            text = content.decode("utf-8-sig")
            if "\x00" in text:
                raise InvalidDocumentError("CSV file contains invalid binary data")
            rows = [
                row
                for row in csv.reader(io.StringIO(text, newline=""), strict=True)
                if row and any(cell.strip() for cell in row)
            ]
        except (UnicodeDecodeError, csv.Error) as exc:
            raise InvalidDocumentError("File is not a valid UTF-8 CSV") from exc
        if len(rows) < 2:
            raise InvalidDocumentError(
                "CSV must contain a header and at least one data row"
            )
        headers = [header.strip().casefold() for header in rows[0]]
        if (
            len(headers) < 2
            or any(not header for header in headers)
            or len(set(headers)) != len(headers)
            or any(len(row) != len(headers) for row in rows[1:])
        ):
            raise InvalidDocumentError("CSV rows must have consistent, unique columns")

    return original_filename, document_type, suffix


def _cleanup_after_database_failure(
    db: Session, storage: DocumentStorage, storage_key: str
) -> None:
    try:
        db.rollback()
    except SQLAlchemyError as exc:
        logger.error("Database rollback failed (%s)", type(exc).__name__)
    try:
        storage.delete(storage_key)
    except StorageError as exc:
        logger.error("Stored document cleanup failed (%s)", type(exc).__name__)


def ingest_document(
    *,
    filename: str | None,
    content_type: str | None,
    content: bytes,
    db: Session,
    storage: DocumentStorage,
) -> Document:
    original_filename, document_type, suffix = _validate_upload(
        filename, content_type, content
    )
    sha256_hash = hashlib.sha256(content).hexdigest()
    try:
        existing = db.scalar(
            select(Document).where(Document.sha256_hash == sha256_hash)
        )
    except SQLAlchemyError as exc:
        raise DocumentPersistenceError from exc
    if existing is not None:
        raise DuplicateDocumentError(existing.id)

    storage_key = storage.save(content, suffix)
    now = datetime.now(UTC)
    document = Document(
        id=uuid4(),
        original_filename=original_filename,
        storage_key=storage_key,
        document_type=document_type,
        file_size=len(content),
        mime_type=content_type.split(";", 1)[0].strip().lower()
        if content_type
        else "",
        sha256_hash=sha256_hash,
        processing_status="uploaded",
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(document)
        db.commit()
    except IntegrityError as exc:
        _cleanup_after_database_failure(db, storage, storage_key)
        try:
            existing = db.scalar(
                select(Document).where(Document.sha256_hash == sha256_hash)
            )
        except SQLAlchemyError as query_error:
            raise DocumentPersistenceError from query_error
        if existing is not None:
            raise DuplicateDocumentError(existing.id) from exc
        raise DocumentPersistenceError from exc
    except SQLAlchemyError as exc:
        _cleanup_after_database_failure(db, storage, storage_key)
        raise DocumentPersistenceError from exc
    return document


def list_documents(
    db: Session, *, limit: int, offset: int
) -> tuple[list[Document], int]:
    try:
        total = db.scalar(select(func.count()).select_from(Document)) or 0
        items = list(
            db.scalars(
                select(Document)
                .order_by(Document.created_at.desc(), Document.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
    except SQLAlchemyError as exc:
        raise DocumentPersistenceError from exc
    return items, total


def get_document(db: Session, document_id: UUID) -> Document | None:
    try:
        return db.get(Document, document_id)
    except SQLAlchemyError as exc:
        raise DocumentPersistenceError from exc
