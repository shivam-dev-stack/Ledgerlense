from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.document import DocumentType


class VendorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    normalized_name: str
    display_name: str
    created_at: datetime
    updated_at: datetime


class VendorPage(BaseModel):
    items: list[VendorRead]
    total: int
    limit: int
    offset: int


class InvoiceItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    tax_amount: Decimal | None
    line_total: Decimal | None


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vendor: VendorRead
    invoice_number: str
    invoice_date: date
    due_date: date | None
    currency: str
    subtotal: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal
    source_document_id: UUID
    extraction_id: UUID
    created_at: datetime
    updated_at: datetime
    items: list[InvoiceItemRead]


class InvoicePage(BaseModel):
    items: list[InvoiceRead]
    total: int
    limit: int
    offset: int


class BankTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_date: date
    description: str | None
    reference_number: str | None
    direction: Literal["debit", "credit"]
    amount: Decimal
    currency: str
    source_document_id: UUID
    extraction_id: UUID
    source_row_number: int
    created_at: datetime


class BankTransactionPage(BaseModel):
    items: list[BankTransactionRead]
    total: int
    limit: int
    offset: int


class NormalizationRowResult(BaseModel):
    source_row_number: int | None = None
    canonical_record_id: UUID | None = None
    status: Literal["created", "already_normalized", "skipped"]
    errors: list[str] = Field(default_factory=list)
    duplicate_invoice_ids: list[UUID] = Field(default_factory=list)


class DocumentNormalizationResult(BaseModel):
    document_id: UUID
    extraction_id: UUID
    extraction_version: int
    document_type: DocumentType
    created_count: int
    existing_count: int
    skipped_count: int
    results: list[NormalizationRowResult]
