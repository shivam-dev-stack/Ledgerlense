from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm import relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.document_extraction import DocumentExtraction


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        CheckConstraint(
            "length(sha256_hash) = 64",
            name="ck_documents_sha256_hash_length",
        ),
        CheckConstraint(
            "document_type IN ('invoice_pdf', 'bank_statement_csv')",
            name="ck_documents_document_type",
        ),
        CheckConstraint(
            "processing_status IN "
            "('uploaded', 'queued', 'processing', 'completed', 'failed')",
            name="ck_documents_processing_status",
        ),
        UniqueConstraint("sha256_hash", name="uq_documents_sha256_hash"),
        UniqueConstraint("storage_key", name="uq_documents_storage_key"),
        Index("ix_documents_created_at", "created_at"),
        Index("ix_documents_type_created_at", "document_type", "created_at"),
        Index("ix_documents_processing_status", "processing_status"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="uploaded"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    extractions: Mapped[list["DocumentExtraction"]] = relationship(
        back_populates="document",
        order_by="DocumentExtraction.extraction_version",
    )

