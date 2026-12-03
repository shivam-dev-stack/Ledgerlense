from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

FindingType = Literal[
    "duplicate_invoice",
    "duplicate_payment",
    "amount_mismatch",
    "unmatched_payment",
    "unusual_payment",
    "overpayment",
    "refund_or_reversal_review",
]
FindingSeverity = Literal["low", "medium", "high", "critical"]
FindingStatus = Literal[
    "open", "under_review", "confirmed", "dismissed", "resolved"
]


class AnomalyDetectionRequest(BaseModel):
    amount_tolerance: Decimal = Field(
        default=Decimal("0.01"),
        ge=0,
        max_digits=18,
        decimal_places=2,
    )
    minimum_vendor_history: int = Field(default=8, ge=8, le=100)


class AnomalyDetectionRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["running", "completed", "failed"]
    rule_set_version: str
    started_at: datetime
    completed_at: datetime | None
    summary: dict[str, Any]
    error_details: dict[str, Any] | None


class AnomalyDetectionRunPage(BaseModel):
    items: list[AnomalyDetectionRunRead]
    total: int
    limit: int
    offset: int


class FindingEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_type: Literal[
        "vendor",
        "invoice",
        "bank_transaction",
        "payment_allocation",
        "document",
        "document_extraction",
        "reconciliation_candidate",
        "reconciliation_run",
        "anomaly_detection_run",
    ]
    source_entity_type: str
    source_entity_id: UUID
    evidence_type: Literal[
        "vendor",
        "invoice",
        "bank_transaction",
        "payment_allocation",
        "source_document",
        "source_pdf_page",
        "source_csv_row",
        "extraction_result",
        "reconciliation_candidate",
        "reconciliation_run",
        "anomaly_detection_run",
        "detection_rule_output",
    ]
    vendor_id: UUID | None
    invoice_id: UUID | None
    bank_transaction_id: UUID | None
    payment_allocation_id: UUID | None
    document_id: UUID | None
    document_extraction_id: UUID | None
    reconciliation_candidate_id: UUID | None
    reconciliation_run_id: UUID | None
    anomaly_detection_run_id: UUID | None
    source_document_id: UUID | None
    source_extraction_id: UUID | None
    source_document_hash: str | None
    source_extraction_version: int | None
    description: str
    source_field: str | None
    page_number: int | None
    source_row_number: int | None
    quoted_text: str | None
    structured_data: dict[str, Any] | None
    expected_value: str | None
    observed_value: str | None
    created_at: datetime


class FindingEvidencePage(BaseModel):
    items: list[FindingEvidenceRead]
    total: int
    limit: int
    offset: int


class FindingStatusEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    from_status: FindingStatus
    to_status: FindingStatus
    reviewer: str
    note: str | None
    changed_at: datetime


class FindingOccurrenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    detection_run_id: UUID
    context_snapshot: dict[str, Any]
    observed_at: datetime


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    finding_type: FindingType
    severity: FindingSeverity
    status: FindingStatus
    title: str
    description: str
    vendor_id: UUID | None
    invoice_id: UUID | None
    bank_transaction_id: UUID | None
    reconciliation_run_id: UUID | None
    detection_run_id: UUID
    rule_id: str
    rule_version: str
    evidence_summary: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    evidence: list[FindingEvidenceRead] = Field(default_factory=list)
    status_events: list[FindingStatusEventRead] = Field(default_factory=list)
    occurrences: list[FindingOccurrenceRead] = Field(default_factory=list)


class FindingPage(BaseModel):
    items: list[FindingRead]
    total: int
    limit: int
    offset: int


class FindingStatusUpdate(BaseModel):
    status: FindingStatus
    reviewer: str = Field(default="operator", min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=1000)


AuditEventType = Literal[
    "finding.created",
    "finding.status_changed",
    "finding.evidence_attached",
    "candidate.reviewed",
    "reconciliation_run.completed",
    "reconciliation_run.failed",
    "detection_run.completed",
    "detection_run.failed",
    "investigation.created",
    "investigation.completed",
    "investigation.partially_investigated",
    "investigation.failed",
    "investigation.report_generated",
]


class AuditEventRead(BaseModel):
    id: UUID
    event_type: AuditEventType
    entity_type: Literal[
        "finding",
        "reconciliation_candidate",
        "reconciliation_run",
        "anomaly_detection_run",
        "investigation",
    ]
    entity_id: UUID
    related_entity_ids: dict[str, UUID]
    occurred_at: datetime
    before: dict[str, Any]
    after: dict[str, Any]
    actor: str | None
    reason: str | None


class AuditEventPage(BaseModel):
    items: list[AuditEventRead]
    total: int
    limit: int
    offset: int
