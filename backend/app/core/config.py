from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_db: str
    postgres_user: str
    postgres_password: SecretStr
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    upload_dir: Path = Path("./storage/uploads")
    max_upload_size_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: int = Field(default=30, gt=0, le=300)
    invoice_extraction_prompt_version: str = "invoice-v1"
    invoice_total_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)
    investigation_model: str | None = None
    investigation_timeout_seconds: int | None = Field(default=None, gt=0, le=300)
    investigation_max_findings: int = Field(default=10, ge=1, le=50)
    investigation_max_tool_calls: int = Field(default=8, ge=1, le=20)
    investigation_max_evidence: int = Field(default=100, ge=1, le=500)
    investigation_graph_recursion_limit: int = Field(default=16, ge=8, le=32)

    @property
    def effective_investigation_model(self) -> str:
        return self.investigation_model or self.gemini_model

    @property
    def effective_investigation_timeout_seconds(self) -> int:
        return self.investigation_timeout_seconds or self.gemini_timeout_seconds

    @field_validator("upload_dir", mode="after")
    @classmethod
    def resolve_relative_upload_dir(cls, value: Path) -> Path:
        return value if value.is_absolute() else (BACKEND_ROOT / value).resolve()

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def empty_gemini_key_is_missing(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()