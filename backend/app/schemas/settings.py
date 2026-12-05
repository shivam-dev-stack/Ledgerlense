from decimal import Decimal

from pydantic import BaseModel


class GeneralSettingsRead(BaseModel):
    application_name: str
    application_version: str
    environment: str | None = None


class AiSettingsRead(BaseModel):
    provider: str
    api_key_configured: bool
    extraction_model: str
    investigation_model: str
    gemini_timeout_seconds: int
    investigation_timeout_seconds: int
    invoice_extraction_prompt_version: str


class ProcessingSettingsRead(BaseModel):
    supported_document_types: list[str]
    supported_file_extensions: list[str]
    max_upload_size_bytes: int
    pdf_text_extraction_available: bool
    ocr_available: bool
    ai_extraction_enabled: bool
    invoice_total_tolerance: Decimal
    investigation_max_findings: int
    investigation_max_tool_calls: int


class StorageSettingsRead(BaseModel):
    storage_backend: str
    upload_storage_configured: bool
    data_retention_policy: str | None = None


class RuntimeSettingsRead(BaseModel):
    general: GeneralSettingsRead
    ai: AiSettingsRead
    processing: ProcessingSettingsRead
    storage: StorageSettingsRead
