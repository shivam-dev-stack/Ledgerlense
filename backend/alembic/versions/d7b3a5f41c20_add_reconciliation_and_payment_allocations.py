"""add reconciliation runs, candidates, allocations, and review events

Revision ID: d7b3a5f41c20
Revises: a6c2043f8d12
Create Date: 2026-12-01 06:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d7b3a5f41c20"
down_revision: Union[str, Sequence[str], None] = "a6c2043f8d12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("algorithm_version", sa.String(length=40), nullable=False),
        sa.Column("summary", JSON_DOCUMENT, nullable=False),
        sa.Column("error_details", JSON_DOCUMENT, nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_reconciliation_runs_status",
        ),
        sa.CheckConstraint(
            "length(trim(algorithm_version)) > 0",
            name="ck_reconciliation_runs_algorithm_version",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_reconciliation_runs_started_at",
        "reconciliation_runs",
        ["started_at"],
    )

    op.create_table(
        "payment_allocations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("bank_transaction_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("allocation_type", sa.String(length=20), nullable=False),
        sa.Column("reconciliation_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "allocated_amount > 0",
            name="ck_payment_allocations_amount_positive",
        ),
        sa.CheckConstraint(
            "allocation_type IN ('automatic', 'approved', 'manual')",
            name="ck_payment_allocations_type",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name="fk_payment_allocations_invoice_id_invoices",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bank_transaction_id"],
            ["bank_transactions.id"],
            name="fk_payment_allocations_bank_transaction_id_bank_transactions",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_run_id"],
            ["reconciliation_runs.id"],
            name="fk_payment_allocations_reconciliation_run_id_reconciliation_runs",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reconciliation_run_id",
            "invoice_id",
            "bank_transaction_id",
            name="uq_payment_allocations_run_invoice_transaction",
        ),
    )
    op.create_index(
        "ix_payment_allocations_invoice_id",
        "payment_allocations",
        ["invoice_id"],
    )
    op.create_index(
        "ix_payment_allocations_transaction_id",
        "payment_allocations",
        ["bank_transaction_id"],
    )

    op.create_table(
        "reconciliation_candidates",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reconciliation_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("candidate_key", sa.String(length=80), nullable=False),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("bank_transaction_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("proposed_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("matching_reasons", JSON_DOCUMENT, nullable=False),
        sa.Column("matching_rule", sa.String(length=40), nullable=False),
        sa.Column("matching_score", sa.Integer(), nullable=False),
        sa.Column("ambiguity_warnings", JSON_DOCUMENT, nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'allocated', 'rejected', 'left_unmatched')",
            name="ck_reconciliation_candidates_status",
        ),
        sa.CheckConstraint(
            "matching_score >= 0 AND matching_score <= 100",
            name="ck_reconciliation_candidates_score",
        ),
        sa.CheckConstraint(
            "proposed_amount IS NULL OR proposed_amount >= 0",
            name="ck_reconciliation_candidates_amount_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_run_id"],
            ["reconciliation_runs.id"],
            name="fk_reconciliation_candidates_reconciliation_run_id_reconciliation_runs",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name="fk_reconciliation_candidates_invoice_id_invoices",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bank_transaction_id"],
            ["bank_transactions.id"],
            name="fk_reconciliation_candidates_bank_transaction_id_bank_transactions",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reconciliation_run_id",
            "candidate_key",
            name="uq_reconciliation_candidates_run_key",
        ),
    )
    op.create_index(
        "ix_reconciliation_candidates_status",
        "reconciliation_candidates",
        ["status"],
    )
    op.create_index(
        "ix_reconciliation_candidates_transaction",
        "reconciliation_candidates",
        ["bank_transaction_id", "status"],
    )

    op.create_table(
        "candidate_review_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("candidate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("reviewer", sa.String(length=100), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("allocation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('approved', 'rejected', 'left_unmatched')",
            name="ck_candidate_review_events_action",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["reconciliation_candidates.id"],
            name="fk_candidate_review_events_candidate_id_reconciliation_candidates",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["allocation_id"],
            ["payment_allocations.id"],
            name="fk_candidate_review_events_allocation_id_payment_allocations",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_candidate_review_events_candidate_created",
        "candidate_review_events",
        ["candidate_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_candidate_review_events_candidate_created",
        table_name="candidate_review_events",
    )
    op.drop_table("candidate_review_events")
    op.drop_index(
        "ix_reconciliation_candidates_transaction",
        table_name="reconciliation_candidates",
    )
    op.drop_index(
        "ix_reconciliation_candidates_status",
        table_name="reconciliation_candidates",
    )
    op.drop_table("reconciliation_candidates")
    op.drop_index(
        "ix_payment_allocations_transaction_id",
        table_name="payment_allocations",
    )
    op.drop_index(
        "ix_payment_allocations_invoice_id",
        table_name="payment_allocations",
    )
    op.drop_table("payment_allocations")
    op.drop_index(
        "ix_reconciliation_runs_started_at",
        table_name="reconciliation_runs",
    )
    op.drop_table("reconciliation_runs")
