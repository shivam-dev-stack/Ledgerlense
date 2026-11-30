from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env",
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
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = Field(default=30, gt=0, le=300)
    invoice_extraction_prompt_version: str = "invoice-v1"
    invoice_total_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)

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
