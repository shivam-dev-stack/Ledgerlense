import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from app.core.config import Settings
from app.integrations import gemini_invoice
from app.integrations.gemini_invoice import (
    GeminiUnavailableError,
    extract_invoice_json,
)
from app.services.csv_extraction import (
    detect_column_mapping,
    parse_bank_statement_csv,
)
from app.services.pdf_extraction import extract_invoice_pdf, extract_pdf_pages
from scripts.generate_synthetic_data import generate_dataset

from app.schemas.extraction import InvoiceExtraction
from decimal import Decimal


def test_invoice_decimal_normalization():
    invoice = InvoiceExtraction.model_validate(
        {
        "subtotal": "7,600.00",
        "tax_amount": "1,368.00",
        "total_amount": "8,968.00",
        }
    )

    assert invoice.subtotal == Decimal("7600.00")
    assert invoice.tax_amount == Decimal("1368.00")
    assert invoice.total_amount == Decimal("8968.00")


@pytest.fixture(scope="module")
def synthetic_artifacts(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("phase5-synthetic")
    generate_dataset(output, seed=1902)
    return output


def _settings(*, api_key: str | None = None) -> Settings:
    return Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        postgres_host="localhost",
        gemini_api_key=api_key,
    )


def _llm_response(
    *,
    pages: list[dict[str, Any]],
    invoice_number: str | None = None,
    total_amount: str | None = None,
) -> str:
    page_text = str(pages[0]["text"])
    invoice_line = next(
        line.strip()
        for line in page_text.splitlines()
        if invoice_number and invoice_number in line
    )
    total_line = next(
        f"Total due INR {total_amount}"
        for line in [" ".join(page_text.split())]
        if total_amount and f"Total due INR {total_amount}" in line
    )
    return json.dumps(
        {
            "invoice_number": invoice_number,
            "vendor_name": "Asterline Industrial Supply",
            "invoice_date": "2026-03-01",
            "due_date": None,
            "currency": "INR",
            "subtotal": "100.00",
            "tax_amount": "18.00",
            "total_amount": total_amount,
            "purchase_order_number": None,
            "line_items": [],
            "field_evidence": [
                {
                    "field_name": "invoice_number",
                    "page_number": 1,
                    "snippet": invoice_line,
                },
                {
                    "field_name": "total_amount",
                    "page_number": 1,
                    "snippet": total_line,
                },
            ],
        }
    )


def test_invoice_provider_omits_deprecated_sampling_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> Any:
            seen["temperature"] = kwargs["config"].temperature
            return type("Response", (), {"text": "{}"})()

    class FakeClient:
        models = FakeModels()

        def __init__(self, *, api_key: str, http_options: Any) -> None:
            seen["api_key"] = api_key

        def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(gemini_invoice.genai, "Client", FakeClient)
    result = extract_invoice_json(
        pages=[{"page_number": 1, "text": "synthetic invoice"}],
        settings=_settings(api_key="test-key"),
    )

    assert result == "{}"
    assert seen == {
        "api_key": "test-key",
        "temperature": None,
        "closed": True,
    }


def test_extracts_text_from_synthetic_invoice_with_page_reference(
    synthetic_artifacts: Path,
) -> None:
    canonical = json.loads(
        (synthetic_artifacts / "canonical_data.json").read_text(encoding="utf-8")
    )
    invoice = canonical["invoices"][0]
    pdf_path = synthetic_artifacts / "invoices" / invoice["document_filename"]
    pages = extract_pdf_pages(pdf_path.read_bytes())

    assert len(pages) == 1
    assert invoice["invoice_number"] in pages[0]["text"]
    assert invoice["total_amount"] in pages[0]["text"]


def test_pdf_without_text_is_marked_as_needing_ocr() -> None:
    document = pymupdf.open()
    document.new_page()
    blank_pdf = document.tobytes()
    document.close()

    result = extract_invoice_pdf(blank_pdf, settings=_settings())

    assert result["status"] == "needs_ocr"
    assert result["raw_extraction"]["text_pages"][0]["text"] == ""
    assert result["validation_errors"][0]["code"] == "ocr_required"


def test_missing_gemini_key_preserves_pdf_text_and_waits_for_ai(
    synthetic_artifacts: Path,
) -> None:
    pdf_path = next((synthetic_artifacts / "invoices").glob("*.pdf"))
    result = extract_invoice_pdf(pdf_path.read_bytes(), settings=_settings())

    assert result["status"] == "awaiting_ai"
    assert result["raw_extraction"]["text_pages"][0]["text"]
    assert result["validation_errors"][0]["code"] == "missing_gemini_api_key"


def test_validated_invoice_keeps_only_verifiable_field_evidence(
    synthetic_artifacts: Path,
) -> None:
    canonical = json.loads(
        (synthetic_artifacts / "canonical_data.json").read_text(encoding="utf-8")
    )
    invoice = canonical["invoices"][0]
    pdf_path = synthetic_artifacts / "invoices" / invoice["document_filename"]
    pages = extract_pdf_pages(pdf_path.read_bytes())

    result = extract_invoice_pdf(
        pdf_path.read_bytes(),
        settings=_settings(api_key="mock-key"),
        gemini_extractor=lambda **_: _llm_response(
            pages=pages,
            invoice_number=invoice["invoice_number"],
            total_amount=invoice["total_amount"],
        ),
    )

    assert result["status"] == "partial"
    extracted = result["raw_extraction"]["validated_extraction"]
    assert extracted["invoice_number"] == invoice["invoice_number"]
    assert extracted["total_amount"] == invoice["total_amount"]
    assert {issue["code"] for issue in result["validation_errors"]} == {
        "missing_source_reference"
    }
    assert all(
        evidence["page_number"] == 1
        for evidence in extracted["field_evidence"]
    )


def test_missing_invoice_fields_remain_null_and_are_reported(
    synthetic_artifacts: Path,
) -> None:
    pdf_path = next((synthetic_artifacts / "invoices").glob("*.pdf"))
    response = json.dumps(
        {
            "invoice_number": None,
            "vendor_name": None,
            "invoice_date": None,
            "due_date": None,
            "currency": None,
            "subtotal": None,
            "tax_amount": None,
            "total_amount": None,
            "purchase_order_number": None,
            "line_items": [],
            "field_evidence": [],
        }
    )

    result = extract_invoice_pdf(
        pdf_path.read_bytes(),
        settings=_settings(api_key="mock-key"),
        gemini_extractor=lambda **_: response,
    )

    assert result["status"] == "partial"
    assert result["raw_extraction"]["validated_extraction"]["invoice_number"] is None
    assert {item["field"] for item in result["validation_errors"]} == {
        "invoice_number",
        "vendor_name",
        "invoice_date",
        "currency",
        "total_amount",
    }


def test_invalid_gemini_output_is_preserved_and_failed(
    synthetic_artifacts: Path,
) -> None:
    pdf_path = next((synthetic_artifacts / "invoices").glob("*.pdf"))
    bad_response = '{"invoice_date": "not-a-date"'

    result = extract_invoice_pdf(
        pdf_path.read_bytes(),
        settings=_settings(api_key="mock-key"),
        gemini_extractor=lambda **_: bad_response,
    )

    assert result["status"] == "failed"
    assert result["raw_extraction"]["raw_model_response"] == bad_response
    assert result["validation_errors"][0]["code"] == "invalid_model_output"


def test_gemini_provider_failure_preserves_pdf_text_and_awaits_ai(
    synthetic_artifacts: Path,
) -> None:
    pdf_path = next((synthetic_artifacts / "invoices").glob("*.pdf"))

    def failed_provider(**_: Any) -> str:
        raise GeminiUnavailableError("provider_error")

    result = extract_invoice_pdf(
        pdf_path.read_bytes(),
        settings=_settings(api_key="mock-key"),
        gemini_extractor=failed_provider,
    )

    assert result["status"] == "awaiting_ai"
    assert result["raw_extraction"]["text_pages"][0]["text"]
    assert result["raw_extraction"]["provider_error_code"] == "provider_error"


def test_csv_header_mapping_supports_common_variations() -> None:
    headers = [
        "Value Date",
        "Particulars",
        "Withdrawals",
        "Deposits",
        "Ref No",
        "CCY",
    ]
    assert detect_column_mapping(headers) == {
        "transaction_date": "Value Date",
        "description": "Particulars",
        "debit": "Withdrawals",
        "credit": "Deposits",
        "reference_number": "Ref No",
        "currency": "CCY",
    }


def test_csv_extracts_synthetic_bank_statement_and_preserves_rows(
    synthetic_artifacts: Path,
) -> None:
    source = (synthetic_artifacts / "bank_statement.csv").read_bytes()
    canonical = json.loads(
        (synthetic_artifacts / "canonical_data.json").read_text(encoding="utf-8")
    )
    result = parse_bank_statement_csv(source)

    assert result["validation_errors"] == []
    assert len(result["rows"]) == 200
    assert result["rows"][0]["source_row_number"] == 2
    assert result["rows"][0]["source_values"]["transaction_id"] == "TXN-0001"
    assert result["rows"][0]["direction"] == "debit"
    assert result["rows"][0]["amount"] == canonical["transactions"][0]["amount"]
    assert result["rows"][0]["currency"] == "INR"
    assert result["rows"][-1]["source_row_number"] == 201


def test_csv_debit_credit_and_signed_amount_interpretation() -> None:
    split = parse_bank_statement_csv(
        b"Date,Narration,Debit,Credit,Currency,UTR\n"
        b"2026-11-30,Purchase,1, ,INR,D-1\n"
        b"01/12/2026,Refund,,2.50,INR,C-1\n"
    )
    signed = parse_bank_statement_csv(
        b"Posting Date,Details,Amount,Reference\n"
        b"2026-11-30,Debit,-12.25,R-1\n"
        b"2026-12-01,Credit,20.00,R-2\n"
    )

    assert split["rows"][0]["direction"] == "debit"
    assert split["rows"][0]["amount"] == "1"
    assert split["rows"][1]["direction"] == "credit"
    assert split["rows"][1]["transaction_date"] == "2026-12-01"
    assert signed["rows"][0]["direction"] == "debit"
    assert signed["rows"][0]["amount"] == "12.25"
    assert signed["rows"][1]["direction"] == "credit"
    assert signed["rows"][1]["amount"] == "20.00"


def test_csv_configured_mapping_and_invalid_values_are_reported() -> None:
    result = parse_bank_statement_csv(
        b"Booked,Details,Out,In,Ref\n"
        b"not-a-date,Purchase,,bad-amount,R-1\n",
        configured_mapping={
            "transaction_date": "Booked",
            "description": "Details",
            "debit": "Out",
            "credit": "In",
            "reference_number": "Ref",
        },
    )

    assert result["column_mapping"]["transaction_date"] == "Booked"
    row = result["rows"][0]
    assert row["source_row_number"] == 2
    assert row["source_values"] == {
        "Booked": "not-a-date",
        "Details": "Purchase",
        "Out": "",
        "In": "bad-amount",
        "Ref": "R-1",
    }
    assert row["status"] == "invalid"
    assert row["errors"] == [
        "Transaction date is invalid",
        "Transaction amount is invalid",
    ]


def test_csv_reports_malformed_rows_and_conflicting_amount_columns() -> None:
    result = parse_bank_statement_csv(
        b"Date,Description,Debit,Credit\n"
        b"2026-11-30,Conflicting,1,2\n"
        b"2026-12-01,Ragged,3\n"
    )

    assert result["rows"][0]["status"] == "invalid"
    assert "Both debit and credit amounts are present" in result["rows"][0]["errors"]
    assert result["rows"][1]["status"] == "invalid"
    assert "Expected 4 columns but found 3" in result["rows"][1]["errors"]
