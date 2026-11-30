from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool


def test_initial_migration_applies_without_domain_tables() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
    )

    try:
        with engine.connect() as connection:
            config = Config("alembic.ini")
            config.attributes["connection"] = connection

            command.upgrade(config, "head")

            assert inspect(connection).get_table_names() == ["alembic_version"]
            version = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            assert version == "2d62d259d506"
    finally:
        engine.dispose()
