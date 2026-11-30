import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from app.schemas.extraction import ExtractedTransactionRow

HEADER_ALIASES = {
    "transaction_date": {
        "date",
        "transactiondate",
        "txndate",
        "postingdate",
        "valuedate",
        "bookdate",
        "statementdate",
    },
    "description": {
        "description",
        "narration",
        "details",
        "particulars",
        "transactiondetails",
        "remarks",
        "memo",
        "narrative",
        "transactionremarks",
    },
    "debit": {
        "debit",
        "debitamount",
        "withdrawal",
        "withdrawals",
        "moneyout",
        "paidout",
        "dr",
        "dramount",
    },
    "credit": {
        "credit",
        "creditamount",
        "deposit",
        "deposits",
        "moneyin",
        "paidin",
        "cr",
        "cramount",
    },
    "amount": {"amount", "transactionamount", "value"},
    "currency": {"currency", "ccy"},
    "reference_number": {
        "reference",
        "referencenumber",
        "referenceno",
        "refno",
        "transactionid",
        "utr",
        "chequeno",
    },
}
DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d %b %Y",
    "%d %B %Y",
)


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def detect_column_mapping(headers: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for header in headers:
        normalized = _normalize_header(header)
        for field, aliases in HEADER_ALIASES.items():
            if normalized in aliases and field not in mapping:
                mapping[field] = header
                break
    return mapping


def _parse_date(value: str) -> date:
    value = value.strip()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        for date_format in DATE_FORMATS:
            try:
                return datetime.strptime(value, date_format).date()
            except ValueError:
                continue
    raise ValueError("invalid transaction date")


def _parse_amount(value: str) -> Decimal:
    cleaned = value.strip().replace(",", "")
    cleaned = re.sub(r"^(?:INR|USD|EUR|GBP)\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("₹", "").replace("$", "").replace("€", "").replace("£", "")
    negative_parentheses = cleaned.startswith("(") and cleaned.endswith(")")
    if negative_parentheses:
        cleaned = cleaned[1:-1]
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("invalid transaction amount") from exc
    if not amount.is_finite():
        raise ValueError("transaction amount must be finite")
    if negative_parentheses:
        amount = -amount
    return amount


def parse_bank_statement_csv(
    content: bytes,
    *,
    configured_mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {
            "column_mapping": {},
            "rows": [],
            "validation_errors": [
                {"code": "invalid_encoding", "message": "CSV must be UTF-8 encoded"}
            ],
        }

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    validation_errors: list[dict[str, Any]] = []
    try:
        headers = next(reader)
    except StopIteration:
        return {
            "column_mapping": {},
            "rows": [],
            "validation_errors": [
                {"code": "empty_csv", "message": "CSV has no header row"}
            ],
        }
    except csv.Error:
        return {
            "column_mapping": {},
            "rows": [],
            "validation_errors": [
                {"code": "malformed_header", "message": "CSV header is malformed"}
            ],
        }

    mapping = detect_column_mapping(headers)
    if configured_mapping:
        for field, header in configured_mapping.items():
            if field not in HEADER_ALIASES or header not in headers:
                validation_errors.append(
                    {
                        "code": "invalid_column_mapping",
                        "field": field,
                        "message": "Configured column mapping does not match the CSV header",
                    }
                )
            else:
                mapping[field] = header

    if "transaction_date" not in mapping:
        validation_errors.append(
            {
                "code": "missing_date_column",
                "message": "No transaction date column was detected",
            }
        )
    has_split_amounts = "debit" in mapping or "credit" in mapping
    if not has_split_amounts and "amount" not in mapping:
        validation_errors.append(
            {
                "code": "missing_amount_column",
                "message": "No amount, debit, or credit column was detected",
            }
        )
    if "currency" not in mapping:
        validation_errors.append(
            {
                "code": "missing_currency_column",
                "message": "No currency column was detected; currency is left unknown",
            }
        )

    rows: list[dict[str, Any]] = []
    previous_line_number = reader.line_num
    while True:
        try:
            cells = next(reader)
        except StopIteration:
            break
        except csv.Error:
            source_row_number = reader.line_num + 1
            validation_errors.append(
                {
                    "code": "malformed_csv_row",
                    "source_row_number": source_row_number,
                    "message": "CSV syntax error prevented parsing this row",
                }
            )
            break

        source_row_number = previous_line_number + 1
        previous_line_number = reader.line_num
        if not cells or not any(cell.strip() for cell in cells):
            validation_errors.append(
                {
                    "code": "blank_row",
                    "source_row_number": source_row_number,
                    "message": "Blank CSV row was skipped",
                }
            )
            continue
        source_values = dict(zip(headers, cells, strict=False))
        errors: list[str] = []
        parsed_date: date | None = None
        description = _mapped_value(source_values, mapping, "description")
        reference = _mapped_value(source_values, mapping, "reference_number")
        currency = _mapped_value(source_values, mapping, "currency") or None
        direction: Literal["debit", "credit"] | None = None
        amount: Decimal | None = None

        if len(cells) != len(headers):
            errors.append(
                f"Expected {len(headers)} columns but found {len(cells)}"
            )
        if "currency" in mapping and currency is None:
            errors.append("Currency is missing")
        date_value = _mapped_value(source_values, mapping, "transaction_date")
        if not date_value:
            errors.append("Transaction date is missing")
        else:
            try:
                parsed_date = _parse_date(date_value)
            except ValueError:
                errors.append("Transaction date is invalid")

        if has_split_amounts:
            debit_value = _mapped_value(source_values, mapping, "debit")
            credit_value = _mapped_value(source_values, mapping, "credit")
            if debit_value and credit_value:
                errors.append("Both debit and credit amounts are present")
            elif debit_value or credit_value:
                direction = "debit" if debit_value else "credit"
                try:
                    amount = abs(_parse_amount(debit_value or credit_value))
                    if amount == 0:
                        errors.append("Transaction amount must be non-zero")
                        amount = None
                except ValueError:
                    errors.append("Transaction amount is invalid")
            else:
                errors.append("Debit and credit amounts are both missing")
        else:
            amount_value = _mapped_value(source_values, mapping, "amount")
            if not amount_value:
                errors.append("Transaction amount is missing")
            else:
                try:
                    signed_amount = _parse_amount(amount_value)
                    if signed_amount == 0:
                        errors.append("Transaction amount must be non-zero")
                    else:
                        direction = "debit" if signed_amount < 0 else "credit"
                        amount = abs(signed_amount)
                except ValueError:
                    errors.append("Transaction amount is invalid")

        rows.append(
            ExtractedTransactionRow(
                source_row_number=source_row_number,
                source_values=source_values,
                source_cells=cells,
                transaction_date=parsed_date,
                description=description or None,
                reference_number=reference or None,
                direction=direction,
                amount=amount,
                currency=currency,
                status="invalid" if errors else "parsed",
                errors=errors,
            ).model_dump(mode="json")
        )
        if errors:
            validation_errors.append(
                {
                    "code": "invalid_transaction_row",
                    "source_row_number": source_row_number,
                    "message": "; ".join(errors),
                }
            )

    return {
        "column_mapping": mapping,
        "rows": rows,
        "validation_errors": validation_errors,
    }


def _mapped_value(
    source_values: dict[str, str], mapping: dict[str, str], field: str
) -> str:
    header = mapping.get(field)
    return source_values.get(header, "").strip() if header else ""
