from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.bank_transaction import BankTransaction
    from app.models.invoice import Invoice

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_reconciliation_runs_status",
        ),
        CheckConstraint(
            "length(trim(algorithm_version)) > 0",
            name="ck_reconciliation_runs_algorithm_version",
        ),
        Index("ix_reconciliation_runs_started_at", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    algorithm_version: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=dict
    )
    error_details: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DOCUMENT, nullable=True
    )
    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="reconciliation_run"
    )
    candidates: Mapped[list["ReconciliationCandidate"]] = relationship(
        back_populates="reconciliation_run"
    )


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        CheckConstraint(
            "allocated_amount > 0",
            name="ck_payment_allocations_amount_positive",
        ),
        CheckConstraint(
            "allocation_type IN ('automatic', 'approved', 'manual')",
            name="ck_payment_allocations_type",
        ),
        UniqueConstraint(
            "reconciliation_run_id",
            "invoice_id",
            "bank_transaction_id",
            name="uq_payment_allocations_run_invoice_transaction",
        ),
        Index("ix_payment_allocations_invoice_id", "invoice_id"),
        Index("ix_payment_allocations_transaction_id", "bank_transaction_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    invoice_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bank_transaction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    allocation_type: Mapped[str] = mapped_column(String(20), nullable=False)
    reconciliation_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    invoice: Mapped["Invoice"] = relationship(back_populates="allocations")
    bank_transaction: Mapped["BankTransaction"] = relationship(
        back_populates="allocations"
    )
    reconciliation_run: Mapped[ReconciliationRun] = relationship(
        back_populates="allocations"
    )


class ReconciliationCandidate(Base):
    __tablename__ = "reconciliation_candidates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'allocated', 'rejected', 'left_unmatched')",
            name="ck_reconciliation_candidates_status",
        ),
        CheckConstraint(
            "matching_score >= 0 AND matching_score <= 100",
            name="ck_reconciliation_candidates_score",
        ),
        CheckConstraint(
            "proposed_amount IS NULL OR proposed_amount >= 0",
            name="ck_reconciliation_candidates_amount_nonnegative",
        ),
        UniqueConstraint(
            "reconciliation_run_id",
            "candidate_key",
            name="uq_reconciliation_candidates_run_key",
        ),
        Index("ix_reconciliation_candidates_status", "status"),
        Index(
            "ix_reconciliation_candidates_transaction",
            "bank_transaction_id",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    reconciliation_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_key: Mapped[str] = mapped_column(String(80), nullable=False)
    invoice_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=True,
    )
    bank_transaction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bank_transactions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    proposed_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    matching_reasons: Mapped[list[str]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=list
    )
    matching_rule: Mapped[str] = mapped_column(String(40), nullable=False)
    matching_score: Mapped[int] = mapped_column(Integer, nullable=False)
    ambiguity_warnings: Mapped[list[str]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reconciliation_run: Mapped[ReconciliationRun] = relationship(
        back_populates="candidates"
    )
    invoice: Mapped["Invoice | None"] = relationship()
    bank_transaction: Mapped["BankTransaction"] = relationship()
    review_events: Mapped[list["CandidateReviewEvent"]] = relationship(
        back_populates="candidate"
    )


class CandidateReviewEvent(Base):
    __tablename__ = "candidate_review_events"
    __table_args__ = (
        CheckConstraint(
            "action IN ('approved', 'rejected', 'left_unmatched')",
            name="ck_candidate_review_events_action",
        ),
        Index(
            "ix_candidate_review_events_candidate_created",
            "candidate_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    candidate_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reconciliation_candidates.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    reviewer: Mapped[str] = mapped_column(
        String(100), nullable=False, default="operator"
    )
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    allocation_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payment_allocations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    candidate: Mapped[ReconciliationCandidate] = relationship(
        back_populates="review_events"
    )
    allocation: Mapped["PaymentAllocation | None"] = relationship()
