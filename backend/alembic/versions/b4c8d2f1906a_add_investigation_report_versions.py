"""add persisted investigation report versions

Revision ID: b4c8d2f1906a
Revises: a0bd124fe632
Create Date: 2026-12-01 07:55:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b4c8d2f1906a"
down_revision: Union[str, Sequence[str], None] = "a0bd124fe632"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "investigation_report_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("investigation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("structured_report", JSON_DOCUMENT, nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "version > 0",
            name="ck_investigation_report_versions_version",
        ),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["investigations.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "investigation_id",
            "version",
            name="uq_investigation_report_versions_investigation_version",
        ),
    )
    op.create_index(
        "ix_investigation_report_versions_generated_at",
        "investigation_report_versions",
        ["generated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_investigation_report_versions_generated_at",
        table_name="investigation_report_versions",
    )
    op.drop_table("investigation_report_versions")
