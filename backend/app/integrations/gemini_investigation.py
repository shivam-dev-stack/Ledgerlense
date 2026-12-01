import logging

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.core.config import Settings

logger = logging.getLogger(__name__)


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
                    response_schema=response_schema,
                    temperature=0,
                ),
            )
        except (errors.APIError, httpx.HTTPError, TimeoutError) as exc:
            logger.warning(
                "Gemini investigation request failed (%s)", type(exc).__name__
            )
            raise GeminiInvestigationError("provider_error") from exc
        finally:
            client.close()

        if not response.text:
            raise GeminiInvestigationError("empty_provider_response")
        return response.text
