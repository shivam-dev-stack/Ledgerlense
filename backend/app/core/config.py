from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL


BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


def _normalize_optional_url(value: object, *, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a URL string")
    stripped = value.strip().rstrip("/")
    if not stripped:
        return None
    parsed = urlsplit(stripped)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{field_name} must be a valid http or https URL")
    return stripped


def _parse_string_list(value: object) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [
            str(item).strip().rstrip("/")
            for item in value
            if str(item).strip()
        ]
    raise ValueError("Expected a list of strings or comma-separated string")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    frontend_url: str = "http://localhost:3000"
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
    clerk_issuer: str | None = None
    clerk_jwks_url: str | None = None
    clerk_authorized_parties: Annotated[list[str], NoDecode] = Field(
        default_factory=list
    )
    clerk_secret_key: SecretStr | None = None
    clerk_jwks_cache_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    clerk_jwks_timeout_seconds: float = Field(default=5.0, gt=0.5, le=30.0)
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=list
    )

    @property
    def effective_investigation_model(self) -> str:
        return self.investigation_model or self.gemini_model

    @property
    def effective_investigation_timeout_seconds(self) -> int:
        return self.investigation_timeout_seconds or self.gemini_timeout_seconds

    @property
    def effective_cors_origins(self) -> list[str]:
        origins = self.cors_allowed_origins or [self.frontend_url]
        deduplicated: list[str] = []
        for origin in origins:
            if origin not in deduplicated:
                deduplicated.append(origin)
        return deduplicated

    @property
    def clerk_configured(self) -> bool:
        return bool(self.clerk_issuer and self.clerk_jwks_url)

    @field_validator("upload_dir", mode="after")
    @classmethod
    def resolve_relative_upload_dir(cls, value: Path) -> Path:
        return value if value.is_absolute() else (BACKEND_ROOT / value).resolve()

    @field_validator("gemini_api_key", "clerk_secret_key", mode="before")
    @classmethod
    def empty_secret_is_missing(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("frontend_url", mode="before")
    @classmethod
    def validate_frontend_url(cls, value: object) -> str:
        normalized = _normalize_optional_url(value, field_name="frontend_url")
        if not normalized:
            raise ValueError("frontend_url cannot be empty")
        return normalized

    @field_validator("clerk_issuer", mode="before")
    @classmethod
    def validate_clerk_issuer(cls, value: object) -> str | None:
        return _normalize_optional_url(value, field_name="clerk_issuer")

    @field_validator("clerk_jwks_url", mode="before")
    @classmethod
    def validate_clerk_jwks_url(cls, value: object) -> str | None:
        return _normalize_optional_url(value, field_name="clerk_jwks_url")

    @field_validator(
        "clerk_authorized_parties", "cors_allowed_origins", mode="before"
    )
    @classmethod
    def validate_string_lists(cls, value: object) -> list[str]:
        return _parse_string_list(value)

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


def validate_startup_configuration(settings: Settings) -> list[str]:
    """Validate critical startup configuration; raise on invalid production auth."""
    warnings: list[str] = []
    if not settings.clerk_configured:
        message = (
            "Clerk authentication is not fully configured "
            "(CLERK_ISSUER and CLERK_JWKS_URL are required to verify tokens)."
        )
        if settings.app_env.strip().lower() == "production":
            raise ValueError(message)
        warnings.append(message)
    if (
        settings.app_env.strip().lower() == "production"
        and not settings.clerk_authorized_parties
    ):
        raise ValueError(
            "CLERK_AUTHORIZED_PARTIES must be configured in production."
        )
    return warnings


@lru_cache
def get_settings() -> Settings:
    return Settings()
