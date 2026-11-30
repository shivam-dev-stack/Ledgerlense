from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool


def test_document_migration_applies_after_initial_empty_schema() -> None:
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
                "documents",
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
            version = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            assert version == "71fd9b5bff21"
    finally:
        engine.dispose()
