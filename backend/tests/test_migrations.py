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
                "anomaly_detection_runs",
                "bank_transactions",
                "candidate_review_events",
                "documents",
                "document_extractions",
                "finding_evidence",
                "finding_occurrences",
                "finding_status_events",
                "findings",
                "invoice_items",
                "invoices",
                "investigation_findings",
                "investigation_report_versions",
                "investigations",
                "payment_allocations",
                "reconciliation_candidates",
                "reconciliation_runs",
                "users",
                "vendors",
            }
            user_columns = {
                column["name"]: column
                for column in inspector.get_columns("users")
            }
            assert {
                "id",
                "clerk_user_id",
                "email",
                "first_name",
                "last_name",
                "image_url",
                "is_active",
                "created_at",
                "updated_at",
            } <= set(user_columns)
            assert user_columns["clerk_user_id"]["nullable"] is False
            assert user_columns["email"]["nullable"] is False
            assert user_columns["is_active"]["nullable"] is False
            assert "uq_users_clerk_user_id" in {
                constraint["name"]
                for constraint in inspector.get_unique_constraints("users")
            }
            assert {
                "ck_users_clerk_user_id_nonempty",
                "ck_users_email_nonempty",
            } <= {
                constraint["name"]
                for constraint in inspector.get_check_constraints("users")
            }
            investigation_columns = {
                column["name"]: column
                for column in inspector.get_columns("investigations")
            }
            assert investigation_columns["status"]["type"].length == 40
            investigation_status_constraint = next(
                constraint["sqltext"]
                for constraint in inspector.get_check_constraints("investigations")
                if constraint["name"] == "ck_investigations_status"
            )
            assert "completed_with_evidence" in investigation_status_constraint
            assert "completed_insufficient_evidence" in investigation_status_constraint
            assert "partially_investigated" in investigation_status_constraint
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
                "id",
                "status",
                "started_at",
                "completed_at",
                "algorithm_version",
                "summary",
                "error_details",
            } == {
                column["name"]
                for column in inspector.get_columns("reconciliation_runs")
            }
            assert {
                "id",
                "invoice_id",
                "bank_transaction_id",
                "allocated_amount",
                "currency",
                "allocation_type",
                "reconciliation_run_id",
                "created_at",
            } == {
                column["name"]
                for column in inspector.get_columns("payment_allocations")
            }
            assert {
                "id",
                "reconciliation_run_id",
                "candidate_key",
                "invoice_id",
                "bank_transaction_id",
                "proposed_amount",
                "currency",
                "matching_reasons",
                "matching_rule",
                "matching_score",
                "ambiguity_warnings",
                "status",
                "created_at",
            } == {
                column["name"]
                for column in inspector.get_columns("reconciliation_candidates")
            }
            assert {
                "id",
                "candidate_id",
                "action",
                "reviewer",
                "notes",
                "allocation_id",
                "created_at",
            } == {
                column["name"]
                for column in inspector.get_columns("candidate_review_events")
            }
            assert {
                "id",
                "status",
                "rule_set_version",
                "started_at",
                "completed_at",
                "summary",
                "error_details",
            } == {
                column["name"]
                for column in inspector.get_columns("anomaly_detection_runs")
            }
            assert {
                "id",
                "finding_type",
                "severity",
                "status",
                "title",
                "description",
                "vendor_id",
                "invoice_id",
                "bank_transaction_id",
                "reconciliation_run_id",
                "detection_run_id",
                "rule_id",
                "rule_version",
                "deduplication_key",
                "evidence_summary",
                "created_at",
                "updated_at",
            } == {column["name"] for column in inspector.get_columns("findings")}
            assert {
                "id",
                "finding_id",
                "source_type",
                "vendor_id",
                "invoice_id",
                "bank_transaction_id",
                "payment_allocation_id",
                "document_id",
                "document_extraction_id",
                "reconciliation_candidate_id",
                "reconciliation_run_id",
                "anomaly_detection_run_id",
                "source_document_id",
                "source_extraction_id",
                "source_document_hash",
                "source_extraction_version",
                "evidence_type",
                "quoted_text",
                "structured_data",
                "description",
                "source_field",
                "page_number",
                "source_row_number",
                "expected_value",
                "observed_value",
                "created_at",
            } == {
                column["name"] for column in inspector.get_columns("finding_evidence")
            }
            assert {
                "id",
                "detection_run_id",
                "finding_id",
                "context_snapshot",
                "observed_at",
            } == {
                column["name"]
                for column in inspector.get_columns("finding_occurrences")
            }
            assert {
                "id",
                "finding_id",
                "from_status",
                "to_status",
                "reviewer",
                "note",
                "changed_at",
            } == {
                column["name"]
                for column in inspector.get_columns("finding_status_events")
            }
            assert {
                "id",
                "user_question",
                "status",
                "workflow_version",
                "model_name",
                "final_report",
                "execution_metadata",
                "error_summary",
                "started_at",
                "completed_at",
            } == {
                column["name"] for column in inspector.get_columns("investigations")
            }
            assert {
                "investigation_id",
                "finding_id",
            } == {
                column["name"]
                for column in inspector.get_columns("investigation_findings")
            }
            assert {
                "id",
                "investigation_id",
                "version",
                "generated_at",
                "structured_report",
                "markdown",
            } == {
                column["name"]
                for column in inspector.get_columns("investigation_report_versions")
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
            assert "fk_payment_allocations_run_id" in {
                foreign_key["name"]
                for foreign_key in inspector.get_foreign_keys("payment_allocations")
            }
            assert {
                "fk_reconciliation_candidates_run_id",
                "fk_reconciliation_candidates_transaction_id",
            } <= {
                foreign_key["name"]
                for foreign_key in inspector.get_foreign_keys(
                    "reconciliation_candidates"
                )
            }
            assert "fk_candidate_review_events_candidate_id" in {
                foreign_key["name"]
                for foreign_key in inspector.get_foreign_keys(
                    "candidate_review_events"
                )
            }
            evidence_checks = {
                constraint["name"]
                for constraint in inspector.get_check_constraints("finding_evidence")
            }
            assert {
                "ck_finding_evidence_single_source",
                "ck_finding_evidence_source_column",
                "ck_finding_evidence_type",
            } <= evidence_checks
            money_columns = {
                column["name"]: column["type"]
                for column in inspector.get_columns("payment_allocations")
            }
            assert money_columns["allocated_amount"].precision == 18
            assert money_columns["allocated_amount"].scale == 2
            version = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            assert version == "d7f4e2a91b30"
            command.downgrade(config, "e2f8c1a94b70")
            downgraded_columns = {
                column["name"]
                for column in inspect(connection).get_columns("finding_evidence")
            }
            assert "evidence_type" not in downgraded_columns
            assert "reconciliation_run_id" not in downgraded_columns
            assert "users" not in inspect(connection).get_table_names()
            assert "investigations" not in inspect(connection).get_table_names()
            assert "investigation_report_versions" not in inspect(
                connection
            ).get_table_names()
            command.upgrade(config, "head")
            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == "d7f4e2a91b30"
    finally:
        engine.dispose()
