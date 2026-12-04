from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

import re

def normalize_decimal_input(value: object) -> object:
    if not isinstance(value, str):
        return value

    value = value.strip()

    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", value):
        return value.replace(",", "")

    return value

InvoiceFieldName = Literal[
    "invoice_number",
    "vendor_name",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
    "purchase_order_number",
    "line_items",
]
ExtractionStatus = Literal[
    "completed",
    "partial",
    "needs_ocr",
    "awaiting_ai",
    "failed",
]


class InvoiceEvidence(BaseModel):
    field_name: InvoiceFieldName
    page_number: int = Field(ge=1)
    snippet: str = Field(min_length=1, max_length=500)


class InvoiceLineItemOutput(BaseModel):
    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    tax_amount: str | None = None
    line_total: str | None = None


class InvoiceModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = None
    vendor_name: str | None = None
    invoice_date: str | None = None
    due_date: str | None = None
    currency: str | None = None
    subtotal: str | None = None
    tax_amount: str | None = None
    total_amount: str | None = None
    purchase_order_number: str | None = None
    line_items: list[InvoiceLineItemOutput] = Field(default_factory=list)
    field_evidence: list[InvoiceEvidence] = Field(default_factory=list)


class InvoiceLineItem(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    tax_amount: Decimal | None = None
    line_total: Decimal | None = None

    @field_validator(
        "quantity",
        "unit_price",
        "tax_amount",
        "line_total",
        mode="before",
    )
    @classmethod
    def normalize_numeric_values(cls, value: object) -> object:
        return normalize_decimal_input(value)


class InvoiceExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = None
    vendor_name: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    purchase_order_number: str | None = None
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    field_evidence: list[InvoiceEvidence] = Field(default_factory=list)

    @field_validator(
        "invoice_number",
        "vendor_name",
        "currency",
        "purchase_order_number",
        mode="before",
    )
    @classmethod
    def blank_text_is_missing(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator(
    "subtotal",
    "tax_amount",
    "total_amount",
    mode="before",
)
    @classmethod
    def normalize_monetary_values(cls, value: object) -> object:
        return normalize_decimal_input(value)

    @field_validator("subtotal", "tax_amount", "total_amount")
    @classmethod
    def monetary_values_are_finite_and_non_negative(
        cls, value: Decimal | None
    ) -> Decimal | None:
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError("Invoice monetary values must be finite and non-negative")
        return value


class ExtractedTransactionRow(BaseModel):
    source_row_number: int = Field(ge=2)
    source_values: dict[str, str]
    source_cells: list[str]
    transaction_date: date | None = None
    description: str | None = None
    reference_number: str | None = None
    direction: Literal["debit", "credit"] | None = None
    amount: Decimal | None = None
    currency: str | None = None
    status: Literal["parsed", "invalid"]
    errors: list[str] = Field(default_factory=list)


class DocumentExtractionMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    extraction_version: int
    extraction_status: ExtractionStatus
    raw_extraction: dict[str, object]
    validation_errors: list[dict[str, object]]
    extracted_at: datetime
    created_at: datetime
