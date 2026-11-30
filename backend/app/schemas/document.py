from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

DocumentType = Literal["invoice_pdf", "bank_statement_csv"]
DocumentProcessingStatus = Literal[
    "uploaded", "queued", "processing", "completed", "failed"
]


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    original_filename: str
    document_type: DocumentType
    file_size: int
    mime_type: str
    sha256_hash: str
    processing_status: DocumentProcessingStatus
    created_at: datetime
    updated_at: datetime


class DocumentPage(BaseModel):
    items: list[DocumentMetadata]
    total: int
    limit: int
    offset: int
