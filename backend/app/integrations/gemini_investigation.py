import logging
import random
import time
from typing import Any, Callable

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.core.config import Settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BASE_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 4.0
TRANSIENT_HTTP_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
TRANSIENT_PROVIDER_STATUSES = frozenset(
    {"RESOURCE_EXHAUSTED", "INTERNAL", "UNAVAILABLE", "DEADLINE_EXCEEDED"}
)


def _strip_unsupported_gemini_schema_keywords(schema: Any) -> None:
    if isinstance(schema, dict):
        schema.pop("additionalProperties", None)
        schema.pop("maxItems", None)
        for value in schema.values():
            _strip_unsupported_gemini_schema_keywords(value)
    elif isinstance(schema, list):
        for value in schema:
            _strip_unsupported_gemini_schema_keywords(value)


def _require_material_claim_citation_fields(schema: dict[str, Any]) -> None:
    definitions = schema.get("$defs")
    if not isinstance(definitions, dict):
        return
    material_claim = definitions.get("MaterialClaim")
    if not isinstance(material_claim, dict):
        return

    required = material_claim.setdefault("required", [])
    for field in ("evidence_ids", "record_ids"):
        if field not in required:
            required.append(field)


class GeminiInvestigationError(Exception):
    def __init__(
        self,
        code: str,
        *,
        retryable: bool | None = None,
        http_status: int | None = None,
        provider_status: str | None = None,
        error_category: str | None = None,
        attempts: int | None = None,
    ) -> None:
        self.code = code
        self.retryable = retryable
        self.http_status = http_status
        self.provider_status = provider_status
        self.error_category = error_category
        self.attempts = attempts
        super().__init__(code)


def _classify_api_error(exc: errors.APIError) -> tuple[bool, str, str]:
    http_status = exc.code if isinstance(exc.code, int) else None
    provider_status = str(exc.status).strip().upper() if exc.status else None
    if http_status in TRANSIENT_HTTP_STATUS_CODES or (
        http_status is None and provider_status in TRANSIENT_PROVIDER_STATUSES
    ):
        if http_status == 429 or provider_status == "RESOURCE_EXHAUSTED":
            return True, "rate_limited", provider_status or "RESOURCE_EXHAUSTED"
        if http_status == 503 or provider_status == "UNAVAILABLE":
            return True, "provider_unavailable", provider_status or "UNAVAILABLE"
        if http_status == 504 or provider_status == "DEADLINE_EXCEEDED":
            return True, "provider_timeout", provider_status or "DEADLINE_EXCEEDED"
        if http_status == 502:
            return True, "provider_bad_gateway", provider_status or "BAD_GATEWAY"
        return True, "provider_internal_error", provider_status or "INTERNAL"

    if http_status in {401, 403} or provider_status in {
        "UNAUTHENTICATED",
        "PERMISSION_DENIED",
        "API_KEY_INVALID",
    }:
        return (
            False,
            "authentication_error",
            provider_status or "PERMISSION_DENIED",
        )
    if http_status in {400, 422} or provider_status in {
        "INVALID_ARGUMENT",
        "FAILED_PRECONDITION",
    }:
        return False, "invalid_request", provider_status or "INVALID_ARGUMENT"
    if http_status == 404 or provider_status == "NOT_FOUND":
        return False, "not_found", provider_status or "NOT_FOUND"
    return (
        False,
        "client_error",
        provider_status or f"HTTP_{http_status or 'ERROR'}",
    )


def _classify_transport_error(
    exc: httpx.HTTPError | TimeoutError,
) -> tuple[bool, str, str, int | None]:
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
        if status_code in TRANSIENT_HTTP_STATUS_CODES:
            category = (
                "rate_limited"
                if status_code == 429
                else "provider_unavailable"
                if status_code == 503
                else "provider_timeout"
                if status_code == 504
                else "provider_bad_gateway"
                if status_code == 502
                else "provider_internal_error"
            )
            return True, category, f"HTTP_{status_code}", status_code
        category = (
            "authentication_error"
            if status_code in {401, 403}
            else "invalid_request"
            if status_code in {400, 422}
            else "client_error"
        )
        return False, category, f"HTTP_{status_code}", status_code
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return True, "provider_timeout", type(exc).__name__, None
    return True, "provider_network_error", type(exc).__name__, None


def _compute_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float,
    max_seconds: float,
    jitter_fn: Callable[[float, float], float],
) -> float:
    exponential = min(max_seconds, base_seconds * (2 ** (attempt - 1)))
    jitter_factor = max(0.0, jitter_fn(0.5, 1.0))
    return round(exponential * jitter_factor, 4)


class GeminiInvestigationProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        base_backoff_seconds: float = BASE_BACKOFF_SECONDS,
        max_backoff_seconds: float = MAX_BACKOFF_SECONDS,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self._settings = settings
        self.model_name = settings.effective_investigation_model
        self._max_attempts = max(1, max_attempts)
        self._base_backoff_seconds = max(0.0, base_backoff_seconds)
        self._max_backoff_seconds = max(0.0, max_backoff_seconds)
        self._sleep_fn = sleep_fn
        self._jitter_fn = jitter_fn

    def generate_json(
        self, *, prompt: str, response_schema: type[BaseModel]
    ) -> str:
        if self._settings.gemini_api_key is None:
            raise GeminiInvestigationError(
                "missing_api_key",
                retryable=False,
                error_category="missing_api_key",
                attempts=0,
            )

        schema = response_schema.model_json_schema()
        _require_material_claim_citation_fields(schema)
        _strip_unsupported_gemini_schema_keywords(schema)

        api_key = self._settings.gemini_api_key.get_secret_value()
        timeout_ms = self._settings.effective_investigation_timeout_seconds * 1000
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=schema,
        )

        for attempt in range(1, self._max_attempts + 1):
            started_at = time.monotonic()
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )
            try:
                response = client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=config,
                )
            except errors.APIError as exc:
                latency_ms = round((time.monotonic() - started_at) * 1000, 2)
                retryable, error_category, provider_status = _classify_api_error(exc)
                http_status = exc.code if isinstance(exc.code, int) else None
                will_retry = retryable and attempt < self._max_attempts
                logger.warning(
                    "Gemini investigation request failed "
                    "(model=%s, attempt=%s/%s, latency_ms=%.2f, http_status=%s, "
                    "provider_status=%s, error_category=%s, retryable=%s, "
                    "will_retry=%s, provider_message=%s)",
                    self.model_name,
                    attempt,
                    self._max_attempts,
                    latency_ms,
                    http_status,
                    provider_status,
                    error_category,
                    retryable,
                    will_retry,
                    exc.message,
                )
                if will_retry:
                    delay = _compute_backoff_seconds(
                        attempt,
                        base_seconds=self._base_backoff_seconds,
                        max_seconds=self._max_backoff_seconds,
                        jitter_fn=self._jitter_fn,
                    )
                    self._sleep_fn(delay)
                    continue
                raise GeminiInvestigationError(
                    "provider_error",
                    retryable=retryable,
                    http_status=http_status,
                    provider_status=provider_status,
                    error_category=error_category,
                    attempts=attempt,
                ) from exc
            except (httpx.HTTPError, TimeoutError) as exc:
                latency_ms = round((time.monotonic() - started_at) * 1000, 2)
                retryable, error_category, provider_status, http_status = (
                    _classify_transport_error(exc)
                )
                will_retry = retryable and attempt < self._max_attempts
                logger.warning(
                    "Gemini investigation request failed "
                    "(model=%s, attempt=%s/%s, latency_ms=%.2f, error_type=%s, "
                    "provider_status=%s, error_category=%s, retryable=%s, "
                    "will_retry=%s)",
                    self.model_name,
                    attempt,
                    self._max_attempts,
                    latency_ms,
                    type(exc).__name__,
                    provider_status,
                    error_category,
                    retryable,
                    will_retry,
                )
                if will_retry:
                    delay = _compute_backoff_seconds(
                        attempt,
                        base_seconds=self._base_backoff_seconds,
                        max_seconds=self._max_backoff_seconds,
                        jitter_fn=self._jitter_fn,
                    )
                    self._sleep_fn(delay)
                    continue
                raise GeminiInvestigationError(
                    "provider_error",
                    retryable=retryable,
                    http_status=http_status,
                    provider_status=provider_status,
                    error_category=error_category,
                    attempts=attempt,
                ) from exc
            finally:
                client.close()

            latency_ms = round((time.monotonic() - started_at) * 1000, 2)
            if not response.text:
                logger.warning(
                    "Gemini investigation request returned empty response "
                    "(model=%s, attempt=%s/%s, latency_ms=%.2f, "
                    "provider_status=EMPTY_RESPONSE)",
                    self.model_name,
                    attempt,
                    self._max_attempts,
                    latency_ms,
                )
                raise GeminiInvestigationError(
                    "empty_provider_response",
                    retryable=False,
                    provider_status="EMPTY_RESPONSE",
                    error_category="empty_provider_response",
                    attempts=attempt,
                )

            logger.info(
                "Gemini investigation request succeeded "
                "(model=%s, attempt=%s/%s, latency_ms=%.2f, provider_status=OK)",
                self.model_name,
                attempt,
                self._max_attempts,
                latency_ms,
            )
            return response.text

        raise GeminiInvestigationError(
            "provider_error",
            retryable=True,
            error_category="provider_unavailable",
            attempts=self._max_attempts,
        )
