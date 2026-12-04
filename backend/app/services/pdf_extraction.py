import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable

import pymupdf
from pydantic import ValidationError
import logging
from app.core.config import Settings
from app.integrations.gemini_invoice import (
    GeminiUnavailableError,
    extract_invoice_json,
)
from app.schemas.extraction import InvoiceExtraction, InvoiceModelOutput

MIN_EXTRACTED_CHARACTERS = 40
REQUIRED_INVOICE_FIELDS = (
    "invoice_number",
    "vendor_name",
    "invoice_date",
    "currency",
    "total_amount",
)

logger = logging.getLogger(__name__)


def extract_pdf_pages(content: bytes) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        for index, page in enumerate(pdf, start=1):
            pages.append(
                {
                    "page_number": index,
                    "text": page.get_text("text"),
                }
            )
    return pages


def _has_sufficient_text(pages: list[dict[str, Any]]) -> bool:
    text = " ".join(str(page["text"]) for page in pages)
    return sum(character.isalnum() for character in text) >= MIN_EXTRACTED_CHARACTERS


def _validate_invoice_output(
    output: InvoiceModelOutput,
    pages: list[dict[str, Any]],
) -> tuple[InvoiceExtraction, list[dict[str, Any]]]:
    validation_errors: list[dict[str, Any]] = []
    values = output.model_dump()
    extraction = InvoiceExtraction.model_validate(values)

    page_text = {
        int(page["page_number"]): re.sub(r"\s+", " ", str(page["text"])).strip()
        for page in pages
    }
    verified_evidence = []
    for evidence in extraction.field_evidence:
        snippet = re.sub(r"\s+", " ", evidence.snippet).strip()
        source_text = page_text.get(evidence.page_number, "")
        if snippet and snippet in source_text:
            verified_evidence.append(evidence)
        else:
            validation_errors.append(
                {
                    "code": "unverified_source_reference",
                    "field": evidence.field_name,
                    "page_number": evidence.page_number,
                    "message": "Source page or snippet could not be verified against the PDF text",
                }
            )
    extraction.field_evidence = verified_evidence

    for field in REQUIRED_INVOICE_FIELDS:
        if getattr(extraction, field) is None:
            validation_errors.append(
                {
                    "code": "missing_invoice_field",
                    "field": field,
                    "message": f"Invoice field '{field}' was not confidently extracted",
                }
            )

    for field in (
        "invoice_number",
        "vendor_name",
        "invoice_date",
        "due_date",
        "currency",
        "subtotal",
        "tax_amount",
        "total_amount",
        "purchase_order_number",
    ):
        value = getattr(extraction, field)
        if value is not None and not any(
            item.field_name == field for item in extraction.field_evidence
        ):
            validation_errors.append(
                {
                    "code": "missing_source_reference",
                    "field": field,
                    "message": "No verifiable source snippet was returned for this field",
                }
            )
    if extraction.line_items and not any(
        item.field_name == "line_items" for item in extraction.field_evidence
    ):
        validation_errors.append(
            {
                "code": "missing_source_reference",
                "field": "line_items",
                "message": "No verifiable source snippet was returned for line items",
            }
        )
    return extraction, validation_errors


def extract_invoice_pdf(
    content: bytes,
    *,
    settings: Settings,
    gemini_extractor: Callable[..., str] | None = None,
) -> dict[str, Any]:
    try:
        pages = extract_pdf_pages(content)
    except (
        pymupdf.FileDataError,
        pymupdf.EmptyFileError,
        ValueError,
        RuntimeError,
    ):
        return {
            "status": "failed",
            "raw_extraction": {"document_type": "invoice_pdf", "text_pages": []},
            "validation_errors": [
                {
                    "code": "invalid_pdf",
                    "message": "The stored file could not be read as a PDF",
                }
            ],
        }

    raw_extraction: dict[str, Any] = {
        "document_type": "invoice_pdf",
        "text_pages": pages,
        "model": settings.gemini_model,
        "prompt_version": settings.invoice_extraction_prompt_version,
        "raw_model_response": None,
        "validated_extraction": None,
    }
    if not _has_sufficient_text(pages):
        return {
            "status": "needs_ocr",
            "raw_extraction": raw_extraction,
            "validation_errors": [
                {
                    "code": "ocr_required",
                    "message": (
                        "PDF text is insufficient; OCR is not configured in this phase"
                    ),
                }
            ],
        }

    if settings.gemini_api_key is None and gemini_extractor is None:
        return {
            "status": "awaiting_ai",
            "raw_extraction": raw_extraction,
            "validation_errors": [
                {
                    "code": "missing_gemini_api_key",
                    "message": "Invoice text was extracted; configure Gemini to structure fields",
                }
            ],
        }

    try:
        response_text = (
            gemini_extractor(pages=pages, settings=settings)
            if gemini_extractor is not None
            else extract_invoice_json(pages=pages, settings=settings)
        )
    except GeminiUnavailableError as exc:
        return {
            "status": "awaiting_ai",
            "raw_extraction": {
                **raw_extraction,
                "provider_error_code": exc.code,
            },
            "validation_errors": [
                {
                    "code": exc.code,
                    "message": "Invoice text was extracted but Gemini structuring is unavailable",
                }
            ],
        }

    raw_extraction["raw_model_response"] = response_text
    try:
        response_data = json.loads(response_text, parse_float=Decimal)
        output = InvoiceModelOutput.model_validate(response_data)
        extracted, validation_errors = _validate_invoice_output(output, pages)
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
        logger.exception(
            "Invoice model output validation failed: error_type=%s",
            type(exc).__name__,
        )

        if isinstance(exc, ValidationError):
            logger.error("Validation details: %s", exc.errors())

        return {
            "status": "failed",
            "raw_extraction": raw_extraction,
            "validation_errors": [
                {
                    "code": "invalid_model_output",
                    "message": "Gemini returned invoice data that did not match the extraction schema",
                }
            ],
        }

    raw_extraction["validated_extraction"] = extracted.model_dump(mode="json")
    raw_extraction["extracted_at"] = datetime.now(UTC).isoformat()
    return {
        "status": "partial" if validation_errors else "completed",
        "raw_extraction": raw_extraction,
        "validation_errors": validation_errors,
    }
