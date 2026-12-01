from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

import pycountry
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReconciliationRunRequest(BaseModel):
    date_window_days: int = Field(default=30, ge=0, le=365)


class ReconciliationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["running", "completed", "failed"]
    started_at: datetime
    completed_at: datetime | None
    algorithm_version: str
    summary: dict
    error_details: dict | None


class ReconciliationRunPage(BaseModel):
    items: list[ReconciliationRunRead]
    total: int
    limit: int
    offset: int


class ReconciliationCandidateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    reconciliation_run_id: UUID
    invoice_id: UUID | None
    bank_transaction_id: UUID
    proposed_amount: Decimal | None
    currency: str
    matching_reasons: list[str]
    matching_rule: str
    matching_score: int = Field(description="Candidate ranking score; not a probability")
    ambiguity_warnings: list[str]
    status: Literal["pending", "allocated", "rejected", "left_unmatched"]
    created_at: datetime
    review_events: list["CandidateReviewEventRead"] = Field(default_factory=list)


class ReconciliationCandidatePage(BaseModel):
    items: list[ReconciliationCandidateRead]
    total: int
    limit: int
    offset: int


class AllocationCreate(BaseModel):
    invoice_id: UUID
    bank_transaction_id: UUID
    allocated_amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(
        min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$"
    )

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if pycountry.currencies.get(alpha_3=normalized) is None:
            raise ValueError("Currency must be a recognized ISO 4217 code")
        return normalized


class PaymentAllocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_id: UUID
    bank_transaction_id: UUID
    allocated_amount: Decimal
    currency: str
    allocation_type: Literal["automatic", "approved", "manual"]
    reconciliation_run_id: UUID
    created_at: datetime


class CandidateReviewRequest(BaseModel):
    action: Literal["approve", "reject", "leave_unmatched"]
    allocated_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=2
    )
    reviewer: str = Field(default="operator", min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class CandidateReviewRead(BaseModel):
    candidate: ReconciliationCandidateRead
    event_id: UUID
    action: Literal["approved", "rejected", "left_unmatched"]
    allocation: PaymentAllocationRead | None


class CandidateReviewEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action: Literal["approved", "rejected", "left_unmatched"]
    reviewer: str
    notes: str | None
    allocation_id: UUID | None
    created_at: datetime


class InvoicePaymentRead(BaseModel):
    invoice_id: UUID
    invoice_amount: Decimal
    allocated_amount: Decimal
    remaining_amount: Decimal
    currency: str
    payment_status: Literal[
        "unpaid", "partially_paid", "paid", "overpaid", "requires_review"
    ]
    allocations: list[PaymentAllocationRead]


class ManualAllocationResponse(BaseModel):
    allocation: PaymentAllocationRead


class TransactionAllocationStatusRead(BaseModel):
    bank_transaction_id: UUID
    transaction_amount: Decimal
    allocated_amount: Decimal
    remaining_amount: Decimal
    currency: str
    allocation_status: Literal[
        "fully_allocated",
        "partially_allocated",
        "unallocated",
        "requires_review",
    ]
