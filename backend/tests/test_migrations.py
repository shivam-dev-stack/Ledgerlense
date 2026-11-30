from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool


def test_canonical_financial_migration_applies_after_document_extractions() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
    )

    try:
        with engine.connect() as connection:
            config = Config("alembic.ini")
            config.attributes["connection"] = connection

            command.upgrade(config, "head")

            inspector = inspect(connection)
            assert set(inspector.get_table_names()) == {
                "alembic_version",
                "bank_transactions",
                "documents",
                "document_extractions",
                "invoice_items",
                "invoices",
                "vendors",
            }
            assert {
                "id",
                "original_filename",
                "storage_key",
                "document_type",
                "file_size",
                "mime_type",
                "sha256_hash",
                "processing_status",
                "created_at",
                "updated_at",
            } == {column["name"] for column in inspector.get_columns("documents")}
            assert {
                "id",
                "document_id",
                "extraction_version",
                "extraction_status",
                "raw_extraction",
                "validation_errors",
                "extracted_at",
                "created_at",
            } == {
                column["name"]
                for column in inspector.get_columns("document_extractions")
            }
            assert {
                "id",
                "normalized_name",
                "display_name",
                "created_at",
                "updated_at",
            } == {column["name"] for column in inspector.get_columns("vendors")}
            assert {
                "id",
                "vendor_id",
                "invoice_number",
                "invoice_date",
                "due_date",
                "currency",
                "subtotal",
                "tax_amount",
                "total_amount",
                "source_document_id",
                "extraction_id",
                "created_at",
                "updated_at",
            } == {column["name"] for column in inspector.get_columns("invoices")}
            assert {
                "id",
                "invoice_id",
                "description",
                "quantity",
                "unit_price",
                "tax_amount",
                "line_total",
            } == {
                column["name"] for column in inspector.get_columns("invoice_items")
            }
            assert {
                "id",
                "transaction_date",
                "description",
                "reference_number",
                "direction",
                "amount",
                "currency",
                "source_document_id",
                "extraction_id",
                "source_row_number",
                "created_at",
            } == {
                column["name"]
                for column in inspector.get_columns("bank_transactions")
            }
            assert {
                "uq_vendors_normalized_name"
            } == {
                constraint["name"]
                for constraint in inspector.get_unique_constraints("vendors")
            }
            assert {"uq_invoices_extraction"} == {
                constraint["name"]
                for constraint in inspector.get_unique_constraints("invoices")
            }
            assert {"uq_bank_transactions_extraction_row"} == {
                constraint["name"]
                for constraint in inspector.get_unique_constraints("bank_transactions")
            }
            money_columns = {
                column["name"]: column["type"]
                for column in inspector.get_columns("bank_transactions")
            }
            assert money_columns["amount"].precision == 18
            assert money_columns["amount"].scale == 2
            version = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            assert version == "a6c2043f8d12"
    finally:
        engine.dispose()
