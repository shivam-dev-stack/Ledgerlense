from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.schemas.settings import (
    AiSettingsRead,
    GeneralSettingsRead,
    ProcessingSettingsRead,
    RuntimeSettingsRead,
    StorageSettingsRead,
)

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=RuntimeSettingsRead)
def get_runtime_settings(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> RuntimeSettingsRead:
    api_key_configured = settings.gemini_api_key is not None
    app_version = getattr(request.app, "version", "0.1.0")
    return RuntimeSettingsRead(
        general=GeneralSettingsRead(
            application_name="LedgerLens",
            application_version=str(app_version),
            environment=None,
        ),
        ai=AiSettingsRead(
            provider="Google Gemini",
            api_key_configured=api_key_configured,
            extraction_model=settings.gemini_model,
            investigation_model=settings.effective_investigation_model,
            gemini_timeout_seconds=settings.gemini_timeout_seconds,
            investigation_timeout_seconds=settings.effective_investigation_timeout_seconds,
            invoice_extraction_prompt_version=settings.invoice_extraction_prompt_version,
        ),
        processing=ProcessingSettingsRead(
            supported_document_types=["invoice_pdf", "bank_statement_csv"],
            supported_file_extensions=[".pdf", ".csv"],
            max_upload_size_bytes=settings.max_upload_size_bytes,
            pdf_text_extraction_available=True,
            ocr_available=False,
            ai_extraction_enabled=api_key_configured,
            invoice_total_tolerance=settings.invoice_total_tolerance,
            investigation_max_findings=settings.investigation_max_findings,
            investigation_max_tool_calls=settings.investigation_max_tool_calls,
        ),
        storage=StorageSettingsRead(
            storage_backend="Local file storage",
            upload_storage_configured=bool(settings.upload_dir),
            data_retention_policy=None,
        ),
    )
