import logging
from typing import Any

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.core.config import Settings

logger = logging.getLogger(__name__)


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
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GeminiInvestigationProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.model_name = settings.effective_investigation_model

    def generate_json(
        self, *, prompt: str, response_schema: type[BaseModel]
    ) -> str:
        if self._settings.gemini_api_key is None:
            raise GeminiInvestigationError("missing_api_key")

        schema = response_schema.model_json_schema()
        _require_material_claim_citation_fields(schema)
        _strip_unsupported_gemini_schema_keywords(schema)

        client = genai.Client(
            api_key=self._settings.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(
                timeout=self._settings.effective_investigation_timeout_seconds * 1000
            ),
        )
        try:
            response = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=schema,
                ),
            )
        except errors.APIError as exc:
            logger.warning(
                "Gemini investigation request failed "
                "(model=%s, http_status=%s, provider_status=%s, "
                "provider_message=%s)",
                self.model_name,
                exc.code,
                exc.status,
                exc.message,
            )
            raise GeminiInvestigationError("provider_error") from exc
        except (httpx.HTTPError, TimeoutError) as exc:
            logger.warning(
                "Gemini investigation request failed "
                "(model=%s, error_type=%s)",
                self.model_name,
                type(exc).__name__,
            )
            raise GeminiInvestigationError("provider_error") from exc
        finally:
            client.close()

        if not response.text:
            raise GeminiInvestigationError("empty_provider_response")
        return response.text
