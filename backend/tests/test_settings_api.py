import asyncio
from pathlib import Path

from uuid import uuid4

import httpx
from pydantic import SecretStr

from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.main import app
from app.models.user import User


def test_settings_endpoint_exposes_safe_runtime_metadata_without_secrets(
    tmp_path: Path,
) -> None:
    secret_key = "AIza-super-secret-do-not-leak"
    secret_db_pw = "db-secret-password-do-not-leak"
    upload_path = tmp_path / "private-storage-path"
    configured_settings = Settings(
        postgres_db="ledgerlens_test",
        postgres_user="ledgerlens_user",
        postgres_password=SecretStr(secret_db_pw),
        upload_dir=upload_path,
        gemini_api_key=SecretStr(secret_key),
        gemini_model="gemini-3.5-flash-lite",
        gemini_timeout_seconds=45,
        investigation_model="gemini-3.5-flash-lite",
        investigation_timeout_seconds=60,
    )

    async def exercise(custom_settings: Settings) -> tuple[int, dict, str]:
        app.dependency_overrides[get_settings] = lambda: custom_settings
        app.dependency_overrides[get_current_user] = lambda: User(
            id=uuid4(),
            clerk_user_id="clerk_test_user",
            email="tester@ledgerlens.test",
            first_name="Test",
            last_name="User",
            is_active=True,
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                response = await client.get("/api/v1/settings")
                return response.status_code, response.json(), response.text
        finally:
            app.dependency_overrides.clear()

    status_code, payload, raw_text = asyncio.run(exercise(configured_settings))
    assert status_code == 200
    assert payload == {
        "general": {
            "application_name": "LedgerLens",
            "application_version": "0.1.0",
            "environment": None,
        },
        "ai": {
            "provider": "Google Gemini",
            "api_key_configured": True,
            "extraction_model": "gemini-3.5-flash-lite",
            "investigation_model": "gemini-3.5-flash-lite",
            "gemini_timeout_seconds": 45,
            "investigation_timeout_seconds": 60,
            "invoice_extraction_prompt_version": "invoice-v1",
        },
        "processing": {
            "supported_document_types": ["invoice_pdf", "bank_statement_csv"],
            "supported_file_extensions": [".pdf", ".csv"],
            "max_upload_size_bytes": 10 * 1024 * 1024,
            "pdf_text_extraction_available": True,
            "ocr_available": False,
            "ai_extraction_enabled": True,
            "invoice_total_tolerance": "0.01",
            "investigation_max_findings": 10,
            "investigation_max_tool_calls": 8,
        },
        "storage": {
            "storage_backend": "Local file storage",
            "upload_storage_configured": True,
            "data_retention_policy": None,
        },
    }
    assert secret_key not in raw_text
    assert secret_db_pw not in raw_text
    assert str(upload_path) not in raw_text
    assert "ledgerlens_user" not in raw_text

    unconfigured_settings = Settings(
        postgres_db="ledgerlens_test",
        postgres_user="ledgerlens_user",
        postgres_password=SecretStr(secret_db_pw),
        upload_dir=upload_path,
        gemini_api_key=None,
    )
    status_code_2, payload_2, _ = asyncio.run(exercise(unconfigured_settings))
    assert status_code_2 == 200
    assert payload_2["ai"]["api_key_configured"] is False
    assert payload_2["processing"]["ai_extraction_enabled"] is False
