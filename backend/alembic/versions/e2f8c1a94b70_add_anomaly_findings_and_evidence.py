"""add anomaly detection runs, findings, and evidence

Revision ID: e2f8c1a94b70
Revises: d7b3a5f41c20
Create Date: 2026-12-01 08:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e2f8c1a94b70"
down_revision: Union[str, Sequence[str], None] = "d7b3a5f41c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "anomaly_detection_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("rule_set_version", sa.String(length=40), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", JSON_DOCUMENT, nullable=False),
        sa.Column("error_details", JSON_DOCUMENT, nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_anomaly_detection_runs_status",
        ),
        sa.CheckConstraint(
            "length(trim(rule_set_version)) > 0",
            name="ck_anomaly_detection_runs_version",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_anomaly_detection_runs_started_at",
        "anomaly_detection_runs",
        ["started_at"],
    )

    op.create_table(
        "findings",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("vendor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("bank_transaction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reconciliation_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("detection_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_id", sa.String(length=80), nullable=False),
        sa.Column("rule_version", sa.String(length=40), nullable=False),
        sa.Column("deduplication_key", sa.String(length=64), nullable=False),
        sa.Column("evidence_summary", JSON_DOCUMENT, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "finding_type IN "
            "('duplicate_invoice', 'duplicate_payment', 'amount_mismatch', "
            "'unmatched_payment', 'unusual_payment', 'overpayment', "
            "'refund_or_reversal_review')",
            name="ck_findings_type",
        ),
        sa.CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_findings_severity",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_findings_status",
        ),
        sa.CheckConstraint(
            "length(trim(rule_id)) > 0 AND length(trim(rule_version)) > 0",
            name="ck_findings_rule_identity",
        ),
        sa.ForeignKeyConstraint(
            ["vendor_id"], ["vendors.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["invoices.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["bank_transaction_id"],
            ["bank_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_run_id"],
            ["reconciliation_runs.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["detection_run_id"],
            ["anomaly_detection_runs.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "deduplication_key", name="uq_findings_deduplication_key"
        ),
    )
    op.create_index(
        "ix_findings_type_status", "findings", ["finding_type", "status"]
    )
    op.create_index(
        "ix_findings_severity_created", "findings", ["severity", "created_at"]
    )
    op.create_index(
        "ix_findings_vendor_created", "findings", ["vendor_id", "created_at"]
    )
    op.create_index("ix_findings_invoice_id", "findings", ["invoice_id"])
    op.create_index(
        "ix_findings_bank_transaction_id",
        "findings",
        ["bank_transaction_id"],
    )
    op.create_index(
        "ix_findings_detection_run_id", "findings", ["detection_run_id"]
    )

    op.create_table(
        "finding_evidence",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_type", sa.String(length=40), nullable=False),
        sa.Column("vendor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("bank_transaction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("payment_allocation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("document_extraction_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "reconciliation_candidate_id", sa.Uuid(as_uuid=True), nullable=True
        ),
        sa.Column("description", sa.String(length=1000), nullable=False),
        sa.Column("source_field", sa.String(length=100), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("source_row_number", sa.Integer(), nullable=True),
        sa.Column("expected_value", sa.String(length=255), nullable=True),
        sa.Column("observed_value", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'document', 'document_extraction', "
            "'reconciliation_candidate')",
            name="ck_finding_evidence_source_type",
        ),
        sa.CheckConstraint(
            "(CASE WHEN vendor_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN bank_transaction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN payment_allocation_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_extraction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_candidate_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_finding_evidence_single_source",
        ),
        sa.CheckConstraint(
            "(source_type = 'vendor' AND vendor_id IS NOT NULL) OR "
            "(source_type = 'invoice' AND invoice_id IS NOT NULL) OR "
            "(source_type = 'bank_transaction' AND bank_transaction_id IS NOT NULL) OR "
            "(source_type = 'payment_allocation' AND payment_allocation_id IS NOT NULL) OR "
            "(source_type = 'document' AND document_id IS NOT NULL) OR "
            "(source_type = 'document_extraction' AND document_extraction_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_candidate' AND reconciliation_candidate_id IS NOT NULL)",
            name="ck_finding_evidence_source_column",
        ),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_finding_evidence_page_positive",
        ),
        sa.CheckConstraint(
            "source_row_number IS NULL OR source_row_number >= 2",
            name="ck_finding_evidence_row_valid",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["vendor_id"], ["vendors.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["invoices.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["bank_transaction_id"],
            ["bank_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_allocation_id"],
            ["payment_allocations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["document_extraction_id"],
            ["document_extractions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_candidate_id"],
            ["reconciliation_candidates.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_finding_evidence_finding_id", "finding_evidence", ["finding_id"]
    )

    op.create_table(
        "finding_occurrences",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("detection_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("context_snapshot", JSON_DOCUMENT, nullable=False),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["detection_run_id"],
            ["anomaly_detection_runs.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "detection_run_id",
            "finding_id",
            name="uq_finding_occurrences_run_finding",
        ),
    )
    op.create_index(
        "ix_finding_occurrences_finding_id",
        "finding_occurrences",
        ["finding_id"],
    )

    op.create_table(
        "finding_status_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("reviewer", sa.String(length=100), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "from_status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_finding_status_events_from_status",
        ),
        sa.CheckConstraint(
            "to_status IN ('open', 'under_review', 'confirmed', 'dismissed', 'resolved')",
            name="ck_finding_status_events_to_status",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_finding_status_events_finding_changed",
        "finding_status_events",
        ["finding_id", "changed_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_finding_status_events_finding_changed",
        table_name="finding_status_events",
    )
    op.drop_table("finding_status_events")
    op.drop_index(
        "ix_finding_occurrences_finding_id", table_name="finding_occurrences"
    )
    op.drop_table("finding_occurrences")
    op.drop_index("ix_finding_evidence_finding_id", table_name="finding_evidence")
    op.drop_table("finding_evidence")
    op.drop_index("ix_findings_detection_run_id", table_name="findings")
    op.drop_index("ix_findings_bank_transaction_id", table_name="findings")
    op.drop_index("ix_findings_invoice_id", table_name="findings")
    op.drop_index("ix_findings_vendor_created", table_name="findings")
    op.drop_index("ix_findings_severity_created", table_name="findings")
    op.drop_index("ix_findings_type_status", table_name="findings")
    op.drop_table("findings")
    op.drop_index(
        "ix_anomaly_detection_runs_started_at",
        table_name="anomaly_detection_runs",
    )
    op.drop_table("anomaly_detection_runs")
