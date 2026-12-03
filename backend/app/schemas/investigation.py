from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

InvestigationStatus = Literal[
    "running",
    "completed",
    "completed_with_evidence",
    "completed_insufficient_evidence",
    "partially_investigated",
    "failed",
]
COMPLETED_INVESTIGATION_STATUSES = frozenset(
    {
        "completed",
        "completed_with_evidence",
        "completed_insufficient_evidence",
    }
)
InvestigationToolName = Literal[
    "get_finding_details",
    "get_finding_evidence",
    "get_invoice_details",
    "get_bank_transaction_details",
    "get_payment_allocations",
    "get_reconciliation_records",
    "get_financial_record_context",
    "get_vendor_payment_history",
    "compare_related_transactions",
]


class InvestigationCreate(BaseModel):
    user_question: str = Field(min_length=1, max_length=4000)
    finding_ids: list[UUID] | None = Field(default=None, max_length=50)

    @field_validator("user_question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Question must not be blank")
        return normalized

    @field_validator("finding_ids")
    @classmethod
    def finding_ids_must_be_unique(
        cls, value: list[UUID] | None
    ) -> list[UUID] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Finding IDs must be unique")
        return value


class PlannedToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: InvestigationToolName
    finding_id: UUID


class InvestigationPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=1000)
    finding_ids: list[UUID] = Field(max_length=50)
    tool_calls: list[PlannedToolCall] = Field(max_length=20)
    questions_to_verify: list[str] = Field(default_factory=list, max_length=20)
    evidence_required: list[str] = Field(default_factory=list, max_length=20)


class ToolResult(BaseModel):
    tool_name: InvestigationToolName
    finding_id: UUID
    record_ids: list[UUID] = Field(default_factory=list)
    data: dict[str, Any]


class EvidenceExamined(BaseModel):
    evidence_id: UUID
    relevance: str = Field(min_length=1, max_length=1000)


class MaterialClaim(BaseModel):
    statement: str = Field(min_length=1, max_length=2000)
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=50)
    record_ids: list[UUID] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def must_reference_evidence_or_records(self) -> "MaterialClaim":
        if not self.evidence_ids and not self.record_ids:
            raise ValueError("Material claims must cite evidence or record IDs")
        return self


class FindingReviewed(BaseModel):
    finding_id: UUID
    status: Literal["open", "under_review", "confirmed", "dismissed", "resolved"]
    assessment: str = Field(min_length=1, max_length=1000)


class InvestigationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: MaterialClaim
    findings_reviewed: list[FindingReviewed] = Field(max_length=50)
    evidence_examined: list[EvidenceExamined] = Field(max_length=200)
    observations: list[MaterialClaim] = Field(max_length=50)
    possible_explanations: list[MaterialClaim] = Field(max_length=50)
    unverified_hypotheses: list[MaterialClaim] = Field(max_length=50)
    unresolved_questions: list[str] = Field(default_factory=list, max_length=50)
    recommended_human_review_actions: list[str] = Field(
        default_factory=list, max_length=50
    )
    limitations: list[str] = Field(default_factory=list, max_length=50)


class InvestigationFindingOverview(BaseModel):
    finding_id: UUID
    title: str
    finding_type: str
    severity: Literal["low", "medium", "high", "critical"]
    review_status: Literal[
        "open", "under_review", "confirmed", "dismissed", "resolved"
    ]


class ReportRecordReference(BaseModel):
    record_type: Literal["vendor", "invoice", "bank_transaction"]
    record_id: UUID
    label: str
    amount: Decimal | None = None
    currency: str | None = None
    transaction_date: date | None = None
    direction: Literal["debit", "credit"] | None = None
    source_row_number: int | None = Field(default=None, ge=2)


class InvestigationEvidenceCitation(BaseModel):
    evidence_id: UUID
    finding_id: UUID
    evidence_type: str
    source_entity_type: str
    source_entity_id: UUID
    source_document_id: UUID | None = None
    source_extraction_id: UUID | None = None
    source_page_number: int | None = Field(default=None, ge=1)
    source_row_number: int | None = Field(default=None, ge=2)
    description: str
    source_field: str | None = None
    expected_value: str | None = None
    observed_value: str | None = None
    quoted_text: str | None = None


class InvestigationFindingAnalysis(BaseModel):
    finding_id: UUID
    title: str
    finding_type: str
    severity: Literal["low", "medium", "high", "critical"]
    review_status: Literal[
        "open", "under_review", "confirmed", "dismissed", "resolved"
    ]
    rule_id: str
    rule_version: str
    review_explanation: str
    related_records: list[ReportRecordReference]
    expected_amount: Decimal | None = None
    observed_amount: Decimal | None = None
    difference_amount: Decimal | None = None
    currency: str | None = None
    evidence_ids: list[UUID]
    record_ids: list[UUID]
    verification_status: Literal["evidence_cited", "evidence_unavailable"]

    @model_validator(mode="after")
    def finding_record_must_be_cited(self) -> "InvestigationFindingAnalysis":
        if self.finding_id not in self.record_ids:
            raise ValueError("Finding analysis must cite its finding record")
        return self


class InvestigationReportDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    investigation_id: UUID
    version: int = Field(ge=1)
    generated_at: datetime
    investigation_objective: str
    executive_summary: MaterialClaim
    verified_observations: list[MaterialClaim]
    findings_overview: list[InvestigationFindingOverview]
    detailed_finding_analysis: list[InvestigationFindingAnalysis]
    evidence_references: list[InvestigationEvidenceCitation]
    potential_explanations: list[MaterialClaim]
    unverified_hypotheses: list[MaterialClaim]
    unresolved_questions: list[str]
    recommended_human_review_actions: list[str]
    limitations_and_disclaimers: list[str]


class InvestigationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_question: str
    status: InvestigationStatus
    related_finding_ids: list[UUID]
    workflow_version: str
    model_name: str
    final_report: InvestigationReport | None
    execution_metadata: dict[str, Any]
    error_summary: dict[str, Any] | None
    started_at: datetime
    completed_at: datetime | None


class InvestigationPage(BaseModel):
    items: list[InvestigationRead]
    total: int
    limit: int
    offset: int


class InvestigationReportResponse(BaseModel):
    investigation_id: UUID
    status: InvestigationStatus
    report: InvestigationReportDocument
    error_summary: dict[str, Any] | None = None
    completed_at: datetime
