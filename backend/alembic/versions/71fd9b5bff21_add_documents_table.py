"""add documents table

Revision ID: 71fd9b5bff21
Revises: 2d62d259d506
Create Date: 2026-11-30 12:30:11.120000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "71fd9b5bff21"
down_revision: Union[str, Sequence[str], None] = "2d62d259d506"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=64), nullable=False),
        sa.Column("document_type", sa.String(length=32), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("processing_status", sa.String(length=20), nullable=False),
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
        sa.CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        sa.CheckConstraint(
            "length(sha256_hash) = 64",
            name="ck_documents_sha256_hash_length",
        ),
        sa.CheckConstraint(
            "document_type IN ('invoice_pdf', 'bank_statement_csv')",
            name="ck_documents_document_type",
        ),
        sa.CheckConstraint(
            "processing_status IN "
            "('uploaded', 'queued', 'processing', 'completed', 'failed')",
            name="ck_documents_processing_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sha256_hash", name="uq_documents_sha256_hash"),
        sa.UniqueConstraint("storage_key", name="uq_documents_storage_key"),
    )
    op.create_index("ix_documents_created_at", "documents", ["created_at"])
    op.create_index(
        "ix_documents_type_created_at",
        "documents",
        ["document_type", "created_at"],
    )
    op.create_index(
        "ix_documents_processing_status",
        "documents",
        ["processing_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_documents_processing_status", table_name="documents")
    op.drop_index("ix_documents_type_created_at", table_name="documents")
    op.drop_index("ix_documents_created_at", table_name="documents")
    op.drop_table("documents")
