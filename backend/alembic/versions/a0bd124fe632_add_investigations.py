"""add persisted investigation workflow records

Revision ID: a0bd124fe632
Revises: f5a97d13c240
Create Date: 2026-12-01 07:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a0bd124fe632"
down_revision: Union[str, Sequence[str], None] = "f5a97d13c240"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "investigations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_question", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("workflow_version", sa.String(length=40), nullable=False),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("final_report", JSON_DOCUMENT, nullable=True),
        sa.Column("execution_metadata", JSON_DOCUMENT, nullable=False),
        sa.Column("error_summary", JSON_DOCUMENT, nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_investigations_status",
        ),
        sa.CheckConstraint(
            "length(trim(workflow_version)) > 0",
            name="ck_investigations_workflow_version",
        ),
        sa.CheckConstraint(
            "length(trim(model_name)) > 0",
            name="ck_investigations_model_name",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_investigations_started_at",
        "investigations",
        ["started_at"],
    )
    op.create_index(
        "ix_investigations_status_started",
        "investigations",
        ["status", "started_at"],
    )
    op.create_table(
        "investigation_findings",
        sa.Column("investigation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["investigation_id"], ["investigations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("investigation_id", "finding_id"),
    )
    op.create_index(
        "ix_investigation_findings_finding_id",
        "investigation_findings",
        ["finding_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_investigation_findings_finding_id",
        table_name="investigation_findings",
    )
    op.drop_table("investigation_findings")
    op.drop_index(
        "ix_investigations_status_started",
        table_name="investigations",
    )
    op.drop_index("ix_investigations_started_at", table_name="investigations")
    op.drop_table("investigations")
