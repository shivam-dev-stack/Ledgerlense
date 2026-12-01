from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.bank_transaction import BankTransaction
    from app.models.document import Document
    from app.models.document_extraction import DocumentExtraction
    from app.models.invoice import Invoice
    from app.models.reconciliation import (
        PaymentAllocation,
        ReconciliationCandidate,
        ReconciliationRun,
    )
    from app.models.vendor import Vendor

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class AnomalyDetectionRun(Base):
    __tablename__ = "anomaly_detection_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_anomaly_detection_runs_status",
        ),
        CheckConstraint(
            "length(trim(rule_set_version)) > 0",
            name="ck_anomaly_detection_runs_version",
        ),
        Index("ix_anomaly_detection_runs_started_at", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    rule_set_version: Mapped[str] = mapped_column(String(40), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    summary: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=dict
    )
    error_details: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DOCUMENT, nullable=True
    )
    findings: Mapped[list["Finding"]] = relationship(
        back_populates="detection_run",
        foreign_keys="Finding.detection_run_id",
    )
    occurrences: Mapped[list["FindingOccurrence"]] = relationship(
        back_populates="detection_run"
    )


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint(
            "finding_type IN "
            "('duplicate_invoice', 'duplicate_payment', 'amount_mismatch', "
            "'unmatched_payment', 'unusual_payment', 'overpayment', "
            "'refund_or_reversal_review')",
            name="ck_findings_type",
        ),
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_findings_severity",
        ),
        CheckConstraint(
            "status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_findings_status",
        ),
        CheckConstraint(
            "length(trim(rule_id)) > 0 AND length(trim(rule_version)) > 0",
            name="ck_findings_rule_identity",
        ),
        UniqueConstraint(
            "deduplication_key",
            name="uq_findings_deduplication_key",
        ),
        Index("ix_findings_type_status", "finding_type", "status"),
        Index("ix_findings_severity_created", "severity", "created_at"),
        Index("ix_findings_vendor_created", "vendor_id", "created_at"),
        Index("ix_findings_invoice_id", "invoice_id"),
        Index("ix_findings_bank_transaction_id", "bank_transaction_id"),
        Index("ix_findings_detection_run_id", "detection_run_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    finding_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(4000), nullable=False)
    vendor_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=True
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True
    )
    bank_transaction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reconciliation_run_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"),
        nullable=True,
    )
    detection_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("anomaly_detection_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(40), nullable=False)
    deduplication_key: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_summary: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=dict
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
    vendor: Mapped["Vendor | None"] = relationship()
    invoice: Mapped["Invoice | None"] = relationship()
    bank_transaction: Mapped["BankTransaction | None"] = relationship()
    reconciliation_run: Mapped["ReconciliationRun | None"] = relationship()
    detection_run: Mapped[AnomalyDetectionRun] = relationship(
        back_populates="findings",
        foreign_keys=[detection_run_id],
    )
    evidence: Mapped[list["FindingEvidence"]] = relationship(
        back_populates="finding", cascade="save-update, merge"
    )
    occurrences: Mapped[list["FindingOccurrence"]] = relationship(
        back_populates="finding"
    )
    status_events: Mapped[list["FindingStatusEvent"]] = relationship(
        back_populates="finding"
    )


class FindingEvidence(Base):
    __tablename__ = "finding_evidence"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'document', 'document_extraction', "
            "'reconciliation_candidate', 'reconciliation_run', "
            "'anomaly_detection_run')",
            name="ck_finding_evidence_source_type",
        ),
        CheckConstraint(
            "(CASE WHEN vendor_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN bank_transaction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN payment_allocation_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_extraction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_candidate_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_run_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN anomaly_detection_run_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_finding_evidence_single_source",
        ),
        CheckConstraint(
            "(source_type = 'vendor' AND vendor_id IS NOT NULL) OR "
            "(source_type = 'invoice' AND invoice_id IS NOT NULL) OR "
            "(source_type = 'bank_transaction' AND bank_transaction_id IS NOT NULL) OR "
            "(source_type = 'payment_allocation' AND payment_allocation_id IS NOT NULL) OR "
            "(source_type = 'document' AND document_id IS NOT NULL) OR "
            "(source_type = 'document_extraction' AND document_extraction_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_candidate' AND reconciliation_candidate_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_run' AND reconciliation_run_id IS NOT NULL) OR "
            "(source_type = 'anomaly_detection_run' AND anomaly_detection_run_id IS NOT NULL)",
            name="ck_finding_evidence_source_column",
        ),
        CheckConstraint(
            "evidence_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'source_document', 'source_pdf_page', "
            "'source_csv_row', 'extraction_result', 'reconciliation_candidate', "
            "'reconciliation_run', 'anomaly_detection_run', "
            "'detection_rule_output')",
            name="ck_finding_evidence_type",
        ),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_finding_evidence_page_positive",
        ),
        CheckConstraint(
            "source_row_number IS NULL OR source_row_number >= 2",
            name="ck_finding_evidence_row_valid",
        ),
        CheckConstraint(
            "source_extraction_version IS NULL OR source_extraction_version > 0",
            name="ck_finding_evidence_extraction_version_positive",
        ),
        CheckConstraint(
            "source_document_hash IS NULL OR length(source_document_hash) = 64",
            name="ck_finding_evidence_document_hash_length",
        ),
        Index("ix_finding_evidence_finding_id", "finding_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("findings.id", ondelete="RESTRICT"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    vendor_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=True
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True
    )
    bank_transaction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    payment_allocation_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payment_allocations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    document_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id", ondelete="RESTRICT"), nullable=True
    )
    document_extraction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("document_extractions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reconciliation_candidate_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_candidates.id", ondelete="RESTRICT"),
        nullable=True,
    )
    anomaly_detection_run_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("anomaly_detection_runs.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reconciliation_run_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"),
        nullable=True,
    )
    source_document_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("documents.id", ondelete="RESTRICT"), nullable=True
    )
    source_extraction_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("document_extractions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    source_field: Mapped[str | None] = mapped_column(String(100), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_row_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_type: Mapped[str] = mapped_column(String(40), nullable=False)
    quoted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    structured_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DOCUMENT, nullable=True
    )
    source_document_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    source_extraction_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    expected_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    observed_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finding: Mapped[Finding] = relationship(back_populates="evidence")

    @property
    def source_entity_type(self) -> str:
        return self.source_type

    @property
    def source_entity_id(self) -> UUID:
        source_id = next(
            (
                getattr(self, column)
                for column in (
                    "vendor_id",
                    "invoice_id",
                    "bank_transaction_id",
                    "payment_allocation_id",
                    "document_id",
                    "document_extraction_id",
                    "reconciliation_candidate_id",
                    "reconciliation_run_id",
                    "anomaly_detection_run_id",
                )
                if getattr(self, column) is not None
            ),
            None,
        )
        if source_id is None:
            raise ValueError("Evidence row has no source entity reference")
        return source_id


@sqlalchemy_event.listens_for(FindingEvidence, "before_update")
def _prevent_finding_evidence_update(
    _mapper: Any, _connection: Any, _target: FindingEvidence
) -> None:
    raise ValueError("Finding evidence is immutable; attach a new evidence record")


@sqlalchemy_event.listens_for(FindingEvidence, "before_delete")
def _prevent_finding_evidence_delete(
    _mapper: Any, _connection: Any, _target: FindingEvidence
) -> None:
    raise ValueError("Finding evidence cannot be deleted")


class FindingOccurrence(Base):
    __tablename__ = "finding_occurrences"
    __table_args__ = (
        UniqueConstraint(
            "detection_run_id",
            "finding_id",
            name="uq_finding_occurrences_run_finding",
        ),
        Index("ix_finding_occurrences_finding_id", "finding_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    detection_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("anomaly_detection_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("findings.id", ondelete="RESTRICT"), nullable=False
    )
    context_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=dict
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    detection_run: Mapped[AnomalyDetectionRun] = relationship(
        back_populates="occurrences"
    )
    finding: Mapped[Finding] = relationship(back_populates="occurrences")


class FindingStatusEvent(Base):
    __tablename__ = "finding_status_events"
    __table_args__ = (
        CheckConstraint(
            "from_status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_finding_status_events_from_status",
        ),
        CheckConstraint(
            "to_status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_finding_status_events_to_status",
        ),
        Index(
            "ix_finding_status_events_finding_changed",
            "finding_id",
            "changed_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("findings.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(100), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finding: Mapped[Finding] = relationship(back_populates="status_events")
