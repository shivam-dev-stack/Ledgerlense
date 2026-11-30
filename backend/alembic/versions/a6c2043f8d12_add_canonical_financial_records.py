"""add canonical vendor, invoice, and bank transaction tables

Revision ID: a6c2043f8d12
Revises: 0e81f6cc0e7e
Create Date: 2026-12-01 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a6c2043f8d12"
down_revision: Union[str, Sequence[str], None] = "0e81f6cc0e7e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vendors",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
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
            "length(trim(normalized_name)) > 0",
            name="ck_vendors_normalized_name_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(display_name)) > 0",
            name="ck_vendors_display_name_nonempty",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("normalized_name", name="uq_vendors_normalized_name"),
    )
    op.create_index("ix_vendors_display_name", "vendors", ["display_name"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("vendor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("invoice_number", sa.String(length=255), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("subtotal", sa.Numeric(18, 2), nullable=True),
        sa.Column("tax_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("total_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("source_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("extraction_id", sa.Uuid(as_uuid=True), nullable=False),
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
            "length(trim(invoice_number)) > 0",
            name="ck_invoices_invoice_number_nonempty",
        ),
        sa.CheckConstraint(
            "subtotal IS NULL OR subtotal >= 0",
            name="ck_invoices_subtotal_nonnegative",
        ),
        sa.CheckConstraint(
            "tax_amount IS NULL OR tax_amount >= 0",
            name="ck_invoices_tax_nonnegative",
        ),
        sa.CheckConstraint(
            "total_amount >= 0",
            name="ck_invoices_total_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["vendor_id"],
            ["vendors.id"],
            name="fk_invoices_vendor_id_vendors",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id"],
            ["documents.id"],
            name="fk_invoices_source_document_id_documents",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_id"],
            ["document_extractions.id"],
            name="fk_invoices_extraction_id_document_extractions",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("extraction_id", name="uq_invoices_extraction"),
    )
    op.create_index(
        "ix_invoices_duplicate_candidate",
        "invoices",
        ["vendor_id", "invoice_number", "currency"],
    )
    op.create_index("ix_invoices_invoice_date", "invoices", ["invoice_date"])
    op.create_index(
        "ix_invoices_source_document", "invoices", ["source_document_id"]
    )

    op.create_table(
        "invoice_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("invoice_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=True),
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("tax_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("line_total", sa.Numeric(18, 2), nullable=True),
        sa.CheckConstraint(
            "quantity IS NULL OR quantity >= 0",
            name="ck_invoice_items_quantity_nonnegative",
        ),
        sa.CheckConstraint(
            "unit_price IS NULL OR unit_price >= 0",
            name="ck_invoice_items_unit_price_nonnegative",
        ),
        sa.CheckConstraint(
            "tax_amount IS NULL OR tax_amount >= 0",
            name="ck_invoice_items_tax_nonnegative",
        ),
        sa.CheckConstraint(
            "line_total IS NULL OR line_total >= 0",
            name="ck_invoice_items_line_total_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name="fk_invoice_items_invoice_id_invoices",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invoice_items_invoice_id", "invoice_items", ["invoice_id"])

    op.create_table(
        "bank_transactions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("reference_number", sa.String(length=255), nullable=True),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source_document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("extraction_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_row_number", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "direction IN ('debit', 'credit')",
            name="ck_bank_transactions_direction",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_bank_transactions_amount_positive",
        ),
        sa.CheckConstraint(
            "source_row_number >= 2",
            name="ck_bank_transactions_source_row_number",
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id"],
            ["documents.id"],
            name="fk_bank_transactions_source_document_id_documents",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_id"],
            ["document_extractions.id"],
            name="fk_bank_transactions_extraction_id_document_extractions",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "extraction_id",
            "source_row_number",
            name="uq_bank_transactions_extraction_row",
        ),
    )
    op.create_index(
        "ix_bank_transactions_transaction_date",
        "bank_transactions",
        ["transaction_date"],
    )
    op.create_index(
        "ix_bank_transactions_source_document",
        "bank_transactions",
        ["source_document_id"],
    )
    op.create_index(
        "ix_bank_transactions_reference_number",
        "bank_transactions",
        ["reference_number"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_bank_transactions_reference_number",
        table_name="bank_transactions",
    )
    op.drop_index(
        "ix_bank_transactions_source_document",
        table_name="bank_transactions",
    )
    op.drop_index(
        "ix_bank_transactions_transaction_date",
        table_name="bank_transactions",
    )
    op.drop_table("bank_transactions")
    op.drop_index("ix_invoice_items_invoice_id", table_name="invoice_items")
    op.drop_table("invoice_items")
    op.drop_index("ix_invoices_source_document", table_name="invoices")
    op.drop_index("ix_invoices_invoice_date", table_name="invoices")
    op.drop_index("ix_invoices_duplicate_candidate", table_name="invoices")
    op.drop_table("invoices")
    op.drop_index("ix_vendors_display_name", table_name="vendors")
    op.drop_table("vendors")
