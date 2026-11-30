"""add append-only document extractions

Revision ID: 0e81f6cc0e7e
Revises: 71fd9b5bff21
Create Date: 2026-11-30 16:15:52

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0e81f6cc0e7e"
down_revision: Union[str, Sequence[str], None] = "71fd9b5bff21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_extractions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("extraction_version", sa.Integer(), nullable=False),
        sa.Column("extraction_status", sa.String(length=20), nullable=False),
        sa.Column(
            "raw_extraction",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "validation_errors",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "extraction_version > 0",
            name="ck_document_extractions_version_positive",
        ),
        sa.CheckConstraint(
            "extraction_status IN "
            "('completed', 'partial', 'needs_ocr', 'awaiting_ai', 'failed')",
            name="ck_document_extractions_status",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_extractions_document_id_documents",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "extraction_version",
            name="uq_document_extractions_document_version",
        ),
    )
    op.create_index(
        "ix_document_extractions_document_created",
        "document_extractions",
        ["document_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_extractions_document_created",
        table_name="document_extractions",
    )
    op.drop_table("document_extractions")
