"""extend finding evidence provenance and source references

Revision ID: f5a97d13c240
Revises: e2f8c1a94b70
Create Date: 2026-12-01 09:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f5a97d13c240"
down_revision: Union[str, Sequence[str], None] = "e2f8c1a94b70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("finding_evidence") as batch_op:
        batch_op.drop_constraint(
            "ck_finding_evidence_source_type", type_="check"
        )
        batch_op.drop_constraint(
            "ck_finding_evidence_single_source", type_="check"
        )
        batch_op.drop_constraint(
            "ck_finding_evidence_source_column", type_="check"
        )
        batch_op.add_column(sa.Column("reconciliation_run_id", sa.Uuid(as_uuid=True)))
        batch_op.add_column(sa.Column("anomaly_detection_run_id", sa.Uuid(as_uuid=True)))
        batch_op.add_column(sa.Column("source_document_id", sa.Uuid(as_uuid=True)))
        batch_op.add_column(sa.Column("source_extraction_id", sa.Uuid(as_uuid=True)))
        batch_op.add_column(sa.Column("source_document_hash", sa.String(length=64)))
        batch_op.add_column(sa.Column("source_extraction_version", sa.Integer()))
        batch_op.add_column(sa.Column("evidence_type", sa.String(length=40)))
        batch_op.add_column(sa.Column("quoted_text", sa.Text()))
        batch_op.add_column(sa.Column("structured_data", JSON_DOCUMENT))
        batch_op.create_foreign_key(
            "fk_finding_evidence_reconciliation_run",
            "reconciliation_runs",
            ["reconciliation_run_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_finding_evidence_anomaly_detection_run",
            "anomaly_detection_runs",
            ["anomaly_detection_run_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_finding_evidence_source_document",
            "documents",
            ["source_document_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_finding_evidence_source_extraction",
            "document_extractions",
            ["source_extraction_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    op.execute(
        sa.text(
            "UPDATE finding_evidence "
            "SET evidence_type = CASE source_type "
            "WHEN 'document' THEN 'source_document' "
            "WHEN 'document_extraction' THEN 'extraction_result' "
            "ELSE source_type END"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET source_document_id = COALESCE("
            "document_id, "
            "(SELECT source_document_id FROM invoices "
            "WHERE invoices.id = finding_evidence.invoice_id), "
            "(SELECT source_document_id FROM bank_transactions "
            "WHERE bank_transactions.id = finding_evidence.bank_transaction_id)) "
            "WHERE document_id IS NOT NULL OR invoice_id IS NOT NULL "
            "OR bank_transaction_id IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET source_extraction_id = COALESCE("
            "document_extraction_id, "
            "(SELECT extraction_id FROM invoices "
            "WHERE invoices.id = finding_evidence.invoice_id), "
            "(SELECT extraction_id FROM bank_transactions "
            "WHERE bank_transactions.id = finding_evidence.bank_transaction_id)) "
            "WHERE document_extraction_id IS NOT NULL OR invoice_id IS NOT NULL "
            "OR bank_transaction_id IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET reconciliation_run_id = "
            "(SELECT reconciliation_run_id FROM findings "
            "WHERE findings.id = finding_evidence.finding_id) "
            "WHERE source_type = 'reconciliation_run' "
            "AND reconciliation_run_id IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET anomaly_detection_run_id = "
            "(SELECT detection_run_id FROM findings "
            "WHERE findings.id = finding_evidence.finding_id) "
            "WHERE source_type = 'anomaly_detection_run' "
            "AND anomaly_detection_run_id IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET source_document_hash = "
            "(SELECT sha256_hash FROM documents "
            "WHERE documents.id = finding_evidence.source_document_id) "
            "WHERE source_document_id IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE finding_evidence SET source_extraction_version = "
            "(SELECT extraction_version FROM document_extractions "
            "WHERE document_extractions.id = finding_evidence.source_extraction_id) "
            "WHERE source_extraction_id IS NOT NULL"
        )
    )

    with op.batch_alter_table("finding_evidence") as batch_op:
        batch_op.alter_column(
            "evidence_type",
            existing_type=sa.String(length=40),
            nullable=False,
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_source_type",
            "source_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'document', 'document_extraction', "
            "'reconciliation_candidate', 'reconciliation_run', "
            "'anomaly_detection_run')",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_single_source",
            "(CASE WHEN vendor_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN bank_transaction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN payment_allocation_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_extraction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_candidate_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_run_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN anomaly_detection_run_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_source_column",
            "(source_type = 'vendor' AND vendor_id IS NOT NULL) OR "
            "(source_type = 'invoice' AND invoice_id IS NOT NULL) OR "
            "(source_type = 'bank_transaction' AND bank_transaction_id IS NOT NULL) OR "
            "(source_type = 'payment_allocation' AND payment_allocation_id IS NOT NULL) OR "
            "(source_type = 'document' AND document_id IS NOT NULL) OR "
            "(source_type = 'document_extraction' AND document_extraction_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_candidate' AND reconciliation_candidate_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_run' AND reconciliation_run_id IS NOT NULL) OR "
            "(source_type = 'anomaly_detection_run' AND anomaly_detection_run_id IS NOT NULL)",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_type",
            "evidence_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'source_document', 'source_pdf_page', "
            "'source_csv_row', 'extraction_result', 'reconciliation_candidate', "
            "'reconciliation_run', 'anomaly_detection_run', "
            "'detection_rule_output')",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_extraction_version_positive",
            "source_extraction_version IS NULL OR source_extraction_version > 0",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_document_hash_length",
            "source_document_hash IS NULL OR length(source_document_hash) = 64",
        )


def downgrade() -> None:
    with op.batch_alter_table("finding_evidence") as batch_op:
        batch_op.drop_constraint("ck_finding_evidence_document_hash_length", type_="check")
        batch_op.drop_constraint(
            "ck_finding_evidence_extraction_version_positive", type_="check"
        )
        batch_op.drop_constraint("ck_finding_evidence_type", type_="check")
        batch_op.drop_constraint(
            "ck_finding_evidence_source_column", type_="check"
        )
        batch_op.drop_constraint(
            "ck_finding_evidence_single_source", type_="check"
        )
        batch_op.drop_constraint(
            "ck_finding_evidence_source_type", type_="check"
        )
        batch_op.drop_column("structured_data")
        batch_op.drop_column("quoted_text")
        batch_op.drop_column("evidence_type")
        batch_op.drop_column("source_extraction_version")
        batch_op.drop_column("source_document_hash")
        batch_op.drop_column("source_extraction_id")
        batch_op.drop_column("source_document_id")
        batch_op.drop_column("anomaly_detection_run_id")
        batch_op.drop_column("reconciliation_run_id")
        batch_op.create_check_constraint(
            "ck_finding_evidence_source_type",
            "source_type IN ('vendor', 'invoice', 'bank_transaction', "
            "'payment_allocation', 'document', 'document_extraction', "
            "'reconciliation_candidate')",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_single_source",
            "(CASE WHEN vendor_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN bank_transaction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN payment_allocation_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN document_extraction_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN reconciliation_candidate_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
        )
        batch_op.create_check_constraint(
            "ck_finding_evidence_source_column",
            "(source_type = 'vendor' AND vendor_id IS NOT NULL) OR "
            "(source_type = 'invoice' AND invoice_id IS NOT NULL) OR "
            "(source_type = 'bank_transaction' AND bank_transaction_id IS NOT NULL) OR "
            "(source_type = 'payment_allocation' AND payment_allocation_id IS NOT NULL) OR "
            "(source_type = 'document' AND document_id IS NOT NULL) OR "
            "(source_type = 'document_extraction' AND document_extraction_id IS NOT NULL) OR "
            "(source_type = 'reconciliation_candidate' AND reconciliation_candidate_id IS NOT NULL)",
        )
