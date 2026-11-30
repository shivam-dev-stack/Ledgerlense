import argparse
import csv
import json
import os
import random
import tempfile
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

DEFAULT_SEED = 20261130
CENT = Decimal("0.01")
TAX_RATE = Decimal("0.18")
VENDOR_COUNT = 10
INVOICE_COUNT = 50
TRANSACTION_COUNT = 200
CSV_FIELDS = (
    "transaction_id",
    "transaction_date",
    "description",
    "reference",
    "debit",
    "credit",
    "balance",
    "currency",
)
REQUIRED_SCENARIO_TYPES = {
    "duplicate_invoice",
    "duplicate_supplier_payment",
    "invoice_amount_mismatch",
    "unmatched_bank_payment",
    "partial_payment",
    "split_payment",
    "multi_invoice_payment",
    "refund_or_reversal",
    "similar_invoice_numbers",
    "legitimate_lookalikes",
}
VENDORS = (
    ("Asterline Industrial Supply", "AST", "fasteners"),
    ("Bluefern Office Materials", "BLF", "paper goods"),
    ("Cedar Peak Electrical", "CPE", "cable assemblies"),
    ("Driftwood Packaging Works", "DPW", "corrugated cartons"),
    ("Emberfield Safety Goods", "ESG", "protective gloves"),
    ("Farside Workshop Tools", "FWT", "precision tools"),
    ("Granite Loop Components", "GLC", "machine fittings"),
    ("Harborlight Cleaning Supply", "HCS", "cleaning concentrate"),
    ("Ironleaf Mechanical Parts", "IMP", "replacement bearings"),
    ("Juniper Vale Facility Goods", "JVG", "maintenance materials"),
)
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data" / "synthetic"


def _money(minor_units: int) -> Decimal:
    return Decimal(minor_units).scaleb(-2).quantize(CENT)


def _money_text(amount: Decimal) -> str:
    return format(amount.quantize(CENT, rounding=ROUND_HALF_UP), ".2f")


def _decimal(value: Any, label: str) -> Decimal:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a decimal string")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{label} is not a valid decimal amount") from exc
    if not amount.is_finite() or amount != amount.quantize(CENT):
        raise ValueError(f"{label} must be finite with at most two decimal places")
    return amount


def _make_invoices(rng: random.Random) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    vendors = [
        {
            "vendor_id": f"VEND-{i:03d}",
            "vendor_name": name,
            "vendor_code": prefix,
        }
        for i, (name, prefix, _) in enumerate(VENDORS, start=1)
    ]
    counts = Counter()
    invoices: list[dict[str, Any]] = []
    for number in range(1, INVOICE_COUNT + 1):
        vendor_index = (number - 1) % VENDOR_COUNT
        vendor = vendors[vendor_index]
        item_description = VENDORS[vendor_index][2]
        counts[vendor["vendor_id"]] += 1
        quantity = rng.randint(1, 5)
        unit_price = _money(rng.randint(12_500, 1_500_000))
        subtotal = unit_price * quantity
        tax = (subtotal * TAX_RATE).quantize(CENT, rounding=ROUND_HALF_UP)
        issue_date = date(2026, 1, 5) + timedelta(days=rng.randint(0, 240))
        invoice_id = f"INV-{number:04d}"
        invoices.append(
            {
                "invoice_id": invoice_id,
                "document_id": f"DOC-{invoice_id}",
                "document_filename": f"invoice-{number:04d}.pdf",
                "vendor_id": vendor["vendor_id"],
                "vendor_name": vendor["vendor_name"],
                "invoice_number": (
                    f"{vendor['vendor_code']}-2026-{counts[vendor['vendor_id']]:04d}"
                ),
                "issue_date": issue_date.isoformat(),
                "due_date": (issue_date + timedelta(days=30)).isoformat(),
                "currency": "INR",
                "line_items": [
                    {
                        "description": item_description,
                        "quantity": quantity,
                        "unit_price": _money_text(unit_price),
                        "line_total": _money_text(subtotal),
                    }
                ],
                "subtotal": _money_text(subtotal),
                "tax_rate": "18.00",
                "tax_amount": _money_text(tax),
                "total_amount": _money_text(subtotal + tax),
            }
        )

    duplicate = invoices[0].copy()
    duplicate.update(
        invoice_id="INV-0011",
        document_id="DOC-INV-0011",
        document_filename="invoice-0011.pdf",
        line_items=[item.copy() for item in invoices[0]["line_items"]],
    )
    invoices[10] = duplicate

    first, second = invoices[20], invoices[30]
    second["line_items"] = [item.copy() for item in first["line_items"]]
    for field in ("subtotal", "tax_rate", "tax_amount", "total_amount"):
        second[field] = first[field]
    return invoices, vendors


def _build_dataset(seed: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rng = random.Random(seed)
    invoices, vendors = _make_invoices(rng)
    invoice_by_id = {item["invoice_id"]: item for item in invoices}
    drafts: list[dict[str, Any]] = []
    allocation_drafts: list[dict[str, Any]] = []

    def add(
        key: str,
        when: date,
        description: str,
        reference: str,
        direction: str,
        amount: Decimal,
        allocations: list[tuple[str, Decimal]] | None = None,
        reversal_of: str | None = None,
    ) -> None:
        drafts.append(
            {
                "key": key,
                "date": when,
                "description": description,
                "reference": reference,
                "direction": direction,
                "amount": amount,
                "reversal_of": reversal_of,
            }
        )
        for invoice_id, allocation_amount in allocations or []:
            allocation_drafts.append(
                {
                    "transaction_key": key,
                    "invoice_id": invoice_id,
                    "amount": allocation_amount,
                }
            )

    def pay(
        key: str,
        invoice_id: str,
        amount: Decimal | None = None,
        offset: int = 8,
        allocations: list[tuple[str, Decimal]] | None = None,
        prefix: str = "NEFT PAYMENT",
    ) -> None:
        invoice = invoice_by_id[invoice_id]
        amount = amount or _decimal(invoice["total_amount"], f"{invoice_id} total")
        add(
            key,
            date.fromisoformat(invoice["issue_date"]) + timedelta(days=offset),
            f"{prefix} TO {invoice['vendor_name']} FOR {invoice['invoice_number']}",
            invoice["invoice_number"],
            "debit",
            amount,
            [(invoice_id, amount)] if allocations is None else allocations,
        )

    special = {f"INV-{i:04d}" for i in range(3, 10)} | {"INV-0011"}
    for invoice in invoices:
        if invoice["invoice_id"] not in special:
            pay(f"payment_{invoice['invoice_id']}", invoice["invoice_id"])

    total_3 = _decimal(invoice_by_id["INV-0003"]["total_amount"], "INV-0003 total")
    pay("duplicate_original", "INV-0003", total_3)
    pay(
        "duplicate_candidate",
        "INV-0003",
        total_3,
        offset=12,
        allocations=[],
        prefix="SECOND NEFT PAYMENT",
    )

    total_4 = _decimal(invoice_by_id["INV-0004"]["total_amount"], "INV-0004 total")
    pay(
        "amount_mismatch",
        "INV-0004",
        total_4 + Decimal("12.34"),
        allocations=[("INV-0004", total_4)],
    )

    total_5 = _decimal(invoice_by_id["INV-0005"]["total_amount"], "INV-0005 total")
    partial = (total_5 * Decimal("0.60")).quantize(CENT, rounding=ROUND_HALF_UP)
    pay("partial_payment", "INV-0005", partial, allocations=[("INV-0005", partial)])

    total_6 = _decimal(invoice_by_id["INV-0006"]["total_amount"], "INV-0006 total")
    split_first = (total_6 * Decimal("0.40")).quantize(CENT, rounding=ROUND_HALF_UP)
    pay("split_first", "INV-0006", split_first, offset=5, prefix="FIRST SPLIT PAYMENT")
    pay(
        "split_second",
        "INV-0006",
        total_6 - split_first,
        offset=11,
        prefix="FINAL SPLIT PAYMENT",
    )

    total_7 = _decimal(invoice_by_id["INV-0007"]["total_amount"], "INV-0007 total")
    total_8 = _decimal(invoice_by_id["INV-0008"]["total_amount"], "INV-0008 total")
    invoice_7, invoice_8 = invoice_by_id["INV-0007"], invoice_by_id["INV-0008"]
    add(
        "multi_invoice",
        date.fromisoformat(invoice_7["issue_date"]) + timedelta(days=10),
        (
            "BULK SUPPLIER SETTLEMENT FOR "
            f"{invoice_7['invoice_number']} AND {invoice_8['invoice_number']}"
        ),
        f"BULK-{invoice_7['invoice_number']}-{invoice_8['invoice_number']}",
        "debit",
        total_7 + total_8,
        [("INV-0007", total_7), ("INV-0008", total_8)],
    )

    total_9 = _decimal(invoice_by_id["INV-0009"]["total_amount"], "INV-0009 total")
    pay("reversed_payment", "INV-0009", total_9)
    add(
        "reversal",
        date.fromisoformat(invoice_by_id["INV-0009"]["issue_date"])
        + timedelta(days=18),
        "BANK REVERSAL OF PRIOR PAYMENT",
        invoice_by_id["INV-0009"]["invoice_number"],
        "credit",
        total_9,
        reversal_of="reversed_payment",
    )
    add(
        "unmatched_payment",
        date(2026, 9, 15),
        "NEFT PAYMENT TO UNIDENTIFIED DEMO SUPPLIER",
        "UTR-DEMO-UNMATCHED-001",
        "debit",
        Decimal("18475.25"),
    )

    for i in range(TRANSACTION_COUNT - len(drafts)):
        if i % 4 == 0:
            direction, amount = "debit", _money(rng.randint(2_500, 90_000))
            description, reference = f"UTILITY AUTOPAY DEMO-{i + 1:04d}", f"UTIL-{i + 1:04d}"
        else:
            direction, amount = "credit", _money(rng.randint(10_000, 250_000))
            description, reference = f"CUSTOMER RECEIPT DEMO-{i + 1:04d}", f"RCPT-{i + 1:04d}"
        add(
            f"routine_{i + 1:03d}",
            date(2026, 2, 1) + timedelta(days=rng.randint(0, 290)),
            description,
            reference,
            direction,
            amount,
        )

    if len(drafts) != TRANSACTION_COUNT:
        raise ValueError(f"Expected {TRANSACTION_COUNT} transactions, generated {len(drafts)}")
    drafts.sort(key=lambda item: (item["date"], item["key"]))

    transaction_ids: dict[str, str] = {}
    transactions: list[dict[str, Any]] = []
    balance = Decimal("5000000.00")
    for index, draft in enumerate(drafts, start=1):
        transaction_id = f"TXN-{index:04d}"
        transaction_ids[draft["key"]] = transaction_id
        balance += draft["amount"] * (-1 if draft["direction"] == "debit" else 1)
        transactions.append(
            {
                "transaction_id": transaction_id,
                "transaction_date": draft["date"].isoformat(),
                "description": draft["description"],
                "reference": draft["reference"],
                "direction": draft["direction"],
                "amount": _money_text(draft["amount"]),
                "currency": "INR",
                "balance": _money_text(balance),
                "source_row_number": index + 1,
                "reversal_of_transaction_id": (
                    transaction_ids[draft["reversal_of"]]
                    if draft["reversal_of"]
                    else None
                ),
            }
        )

    allocations = [
        {
            "allocation_id": f"ALLOC-{i:04d}",
            "invoice_id": item["invoice_id"],
            "transaction_id": transaction_ids[item["transaction_key"]],
            "amount": _money_text(item["amount"]),
            "currency": "INR",
        }
        for i, item in enumerate(allocation_drafts, start=1)
    ]
    canonical = {
        "dataset_version": 1,
        "seed": seed,
        "company": {
            "company_name": "Northstar Workshop Group (Synthetic Demo)",
            "currency": "INR",
        },
        "opening_balance": "5000000.00",
        "vendors": vendors,
        "invoices": invoices,
        "transactions": transactions,
        "payment_allocations": allocations,
    }

    scenario_definitions = [
        ("duplicate_invoice", ["INV-0001", "INV-0011"], ["payment_INV-0001"], "POTENTIAL_DUPLICATE_INVOICE", True,
         "Two invoice documents share vendor, number, date, and total; this is a candidate for human review."),
        ("duplicate_supplier_payment", ["INV-0003"], ["duplicate_original", "duplicate_candidate"], "POTENTIAL_DUPLICATE_PAYMENT", True,
         "Two outgoing transactions share an invoice reference and amount; review reversals before classifying."),
        ("invoice_amount_mismatch", ["INV-0004"], ["amount_mismatch"], "AMOUNT_MISMATCH", True,
         "The referenced debit exceeds the invoice total; its excess remains unallocated."),
        ("unmatched_bank_payment", [], ["unmatched_payment"], "UNMATCHED_PAYMENT", True,
         "A supplier-like debit has no matching invoice reference in this dataset."),
        ("partial_payment", ["INV-0005"], ["partial_payment"], "NONE", False,
         "A valid payment covers part of the invoice; the remaining balance is intentional."),
        ("split_payment", ["INV-0006"], ["split_first", "split_second"], "NONE", False,
         "Two valid debit transactions settle one invoice in full."),
        ("multi_invoice_payment", ["INV-0007", "INV-0008"], ["multi_invoice"], "NONE", False,
         "One debit settles two invoices through explicit allocations."),
        ("refund_or_reversal", ["INV-0009"], ["reversed_payment", "reversal"], "NONE", False,
         "A later credit reverses the referenced debit; both source records remain distinct."),
        ("similar_invoice_numbers", ["INV-0002", "INV-0012"], ["payment_INV-0002", "payment_INV-0012"], "NONE", False,
         "Similar but distinct invoice numbers each have a separate valid payment."),
        ("legitimate_lookalikes", ["INV-0021", "INV-0031"], ["payment_INV-0021", "payment_INV-0031"], "NONE", False,
         "One supplier received equal-amount payments for different invoice numbers."),
    ]
    ground_truth = [
        {
            "scenario_id": f"SCN-{i:03d}",
            "scenario_type": kind,
            "related_invoice_ids": invoice_ids,
            "related_transaction_ids": [transaction_ids[key] for key in keys],
            "expected_anomaly_label": label,
            "is_anomaly_candidate": candidate,
            "explanation": explanation,
        }
        for i, (kind, invoice_ids, keys, label, candidate, explanation) in enumerate(
            scenario_definitions, start=1
        )
    ]
    validate_dataset(canonical, ground_truth)
    return canonical, ground_truth


def validate_dataset(
    canonical: dict[str, Any], ground_truth: list[dict[str, Any]]
) -> None:
    vendors = canonical["vendors"]
    invoices = canonical["invoices"]
    transactions = canonical["transactions"]
    vendor_ids = {item["vendor_id"] for item in vendors}
    invoice_ids = {item["invoice_id"] for item in invoices}
    transaction_ids = {item["transaction_id"] for item in transactions}
    if len(vendors) != VENDOR_COUNT or len(vendor_ids) != len(vendors):
        raise ValueError("Vendor IDs must be unique and match the expected count")
    if len(invoices) != INVOICE_COUNT or len(invoice_ids) != len(invoices):
        raise ValueError("Invoice IDs/count do not match the dataset contract")
    if len(transactions) != TRANSACTION_COUNT or len(transaction_ids) != len(transactions):
        raise ValueError("Transaction IDs/count do not match the dataset contract")

    invoice_by_id = {item["invoice_id"]: item for item in invoices}
    transaction_by_id = {item["transaction_id"]: item for item in transactions}
    vendor_by_id = {item["vendor_id"]: item for item in vendors}
    for invoice in invoices:
        invoice_id = invoice["invoice_id"]
        vendor = vendor_by_id.get(invoice["vendor_id"])
        if vendor is None or invoice["vendor_name"] != vendor["vendor_name"]:
            raise ValueError(f"{invoice_id} references an invalid vendor")
        line_items = invoice["line_items"]
        subtotal = sum(
            (_decimal(item["line_total"], f"{invoice_id} line total") for item in line_items),
            Decimal("0.00"),
        )
        tax_rate = _decimal(invoice["tax_rate"], f"{invoice_id} tax rate")
        tax = _decimal(invoice["tax_amount"], f"{invoice_id} tax")
        total = _decimal(invoice["total_amount"], f"{invoice_id} total")
        if subtotal != _decimal(invoice["subtotal"], f"{invoice_id} subtotal"):
            raise ValueError(f"{invoice_id} line items do not match subtotal")
        if (subtotal * tax_rate / 100).quantize(CENT, rounding=ROUND_HALF_UP) != tax:
            raise ValueError(f"{invoice_id} tax is inconsistent")
        if subtotal + tax != total:
            raise ValueError(f"{invoice_id} total is inconsistent")
        for item in line_items:
            if (
                not isinstance(item["quantity"], int)
                or item["quantity"] <= 0
                or _decimal(item["unit_price"], f"{invoice_id} unit price")
                * item["quantity"]
                != _decimal(item["line_total"], f"{invoice_id} line total")
            ):
                raise ValueError(f"{invoice_id} has an invalid line item")

    balance = _decimal(canonical["opening_balance"], "opening balance")
    for row_number, transaction in enumerate(transactions, start=2):
        transaction_id = transaction["transaction_id"]
        direction = transaction["direction"]
        amount = _decimal(transaction["amount"], f"{transaction_id} amount")
        if direction not in {"debit", "credit"} or amount <= 0:
            raise ValueError(f"{transaction_id} has an invalid direction or amount")
        if transaction["currency"] != canonical["company"]["currency"]:
            raise ValueError(f"{transaction_id} currency does not match the dataset")
        if transaction["source_row_number"] != row_number:
            raise ValueError(f"{transaction_id} source row number is inconsistent")
        balance += amount * (-1 if direction == "debit" else 1)
        if _decimal(transaction["balance"], f"{transaction_id} balance") != balance:
            raise ValueError(f"{transaction_id} running balance is inconsistent")
        reversal_id = transaction["reversal_of_transaction_id"]
        if reversal_id is not None:
            original = transaction_by_id.get(reversal_id)
            if (
                original is None
                or original["direction"] != "debit"
                or direction != "credit"
                or transaction["transaction_date"] < original["transaction_date"]
            ):
                raise ValueError(f"{transaction_id} has an invalid reversal reference")

    invoice_allocated: Counter[str] = Counter()
    transaction_allocated: Counter[str] = Counter()
    allocation_ids: set[str] = set()
    for allocation in canonical["payment_allocations"]:
        allocation_id = allocation["allocation_id"]
        invoice = invoice_by_id.get(allocation["invoice_id"])
        transaction = transaction_by_id.get(allocation["transaction_id"])
        if allocation_id in allocation_ids:
            raise ValueError("Payment allocation IDs must be unique")
        allocation_ids.add(allocation_id)
        if invoice is None or transaction is None:
            raise ValueError(f"{allocation_id} references a missing record")
        if (
            transaction["direction"] != "debit"
            or allocation["currency"] != invoice["currency"]
            or allocation["currency"] != transaction["currency"]
        ):
            raise ValueError(f"{allocation_id} has inconsistent direction/currency")
        amount = _decimal(allocation["amount"], f"{allocation_id} amount")
        if amount <= 0:
            raise ValueError(f"{allocation_id} amount must be positive")
        invoice_allocated[allocation["invoice_id"]] += amount
        transaction_allocated[allocation["transaction_id"]] += amount
    for invoice_id, amount in invoice_allocated.items():
        if amount > _decimal(invoice_by_id[invoice_id]["total_amount"], invoice_id):
            raise ValueError(f"{invoice_id} is over-allocated")
    for transaction_id, amount in transaction_allocated.items():
        if amount > _decimal(transaction_by_id[transaction_id]["amount"], transaction_id):
            raise ValueError(f"{transaction_id} is over-allocated")

    scenarios = Counter(item["scenario_type"] for item in ground_truth)
    if set(scenarios) != REQUIRED_SCENARIO_TYPES or any(
        count != 1 for count in scenarios.values()
    ):
        raise ValueError("Ground truth must contain every required scenario exactly once")
    if len({item["scenario_id"] for item in ground_truth}) != len(ground_truth):
        raise ValueError("Ground-truth scenario IDs must be unique")
    for scenario in ground_truth:
        if not set(scenario["related_invoice_ids"]) <= invoice_ids:
            raise ValueError(f"{scenario['scenario_id']} references a missing invoice")
        if not set(scenario["related_transaction_ids"]) <= transaction_ids:
            raise ValueError(f"{scenario['scenario_id']} references a missing transaction")
        if not scenario["related_transaction_ids"]:
            raise ValueError(f"{scenario['scenario_id']} has no transaction evidence")
        if scenario["is_anomaly_candidate"] != (
            scenario["expected_anomaly_label"] != "NONE"
        ):
            raise ValueError(f"{scenario['scenario_id']} has an inconsistent expected label")


def _invoice_pdf(invoice: dict[str, Any]) -> bytes:
    buffer = BytesIO()
    page_width, page_height = A4
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1, pageCompression=0)
    pdf.setTitle(f"Invoice {invoice['invoice_number']}")
    pdf.setAuthor("LedgerLens Synthetic Dataset")
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(20 * mm, page_height - 25 * mm, "SUPPLIER INVOICE")
    pdf.setFont("Helvetica", 9)
    y = page_height - 42 * mm
    for label, value in (
        ("Supplier", invoice["vendor_name"]),
        ("Invoice number", invoice["invoice_number"]),
        ("Invoice date", invoice["issue_date"]),
        ("Due date", invoice["due_date"]),
        ("Bill to", "Northstar Workshop Group (Synthetic Demo)"),
    ):
        pdf.drawString(20 * mm, y, f"{label}: {value}")
        y -= 6 * mm
    y -= 7 * mm
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(20 * mm, y, "Description")
    pdf.drawRightString(130 * mm, y, "Qty")
    pdf.drawRightString(162 * mm, y, "Unit price (INR)")
    pdf.drawRightString(page_width - 20 * mm, y, "Line total (INR)")
    y -= 3 * mm
    pdf.line(20 * mm, y, page_width - 20 * mm, y)
    y -= 7 * mm
    pdf.setFont("Helvetica", 9)
    for item in invoice["line_items"]:
        pdf.drawString(20 * mm, y, item["description"])
        pdf.drawRightString(130 * mm, y, str(item["quantity"]))
        pdf.drawRightString(162 * mm, y, item["unit_price"])
        pdf.drawRightString(page_width - 20 * mm, y, item["line_total"])
        y -= 6 * mm
    y -= 5 * mm
    for label, amount in (
        ("Subtotal", invoice["subtotal"]),
        (f"Tax ({invoice['tax_rate']}%)", invoice["tax_amount"]),
        ("Total due", invoice["total_amount"]),
    ):
        pdf.drawRightString(160 * mm, y, label)
        pdf.drawRightString(page_width - 20 * mm, y, f"INR {amount}")
        y -= 6 * mm
    pdf.setFont("Helvetica-Oblique", 8)
    pdf.drawString(20 * mm, 18 * mm, "Synthetic demonstration document.")
    pdf.save()
    return buffer.getvalue()


def _csv_bytes(transactions: list[dict[str, Any]]) -> bytes:
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for transaction in transactions:
        amount = transaction["amount"]
        writer.writerow(
            {
                "transaction_id": transaction["transaction_id"],
                "transaction_date": transaction["transaction_date"],
                "description": transaction["description"],
                "reference": transaction["reference"],
                "debit": amount if transaction["direction"] == "debit" else "",
                "credit": amount if transaction["direction"] == "credit" else "",
                "balance": transaction["balance"],
                "currency": transaction["currency"],
            }
        )
    return output.getvalue().encode("utf-8")


def _write_atomically(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(content)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _validate_artifacts(
    output_dir: Path, canonical: dict[str, Any], ground_truth: list[dict[str, Any]]
) -> None:
    invoice_dir = output_dir / "invoices"
    expected_names = {item["document_filename"] for item in canonical["invoices"]}
    labels = {item["expected_anomaly_label"] for item in ground_truth} - {"NONE"}
    if {path.name for path in invoice_dir.glob("*.pdf")} != expected_names:
        raise ValueError("Generated PDF files do not match canonical invoices")
    for invoice in canonical["invoices"]:
        pdf = (invoice_dir / invoice["document_filename"]).read_bytes()
        if (
            not pdf.startswith(b"%PDF-")
            or invoice["invoice_number"].encode("ascii") not in pdf
            or invoice["total_amount"].encode("ascii") not in pdf
        ):
            raise ValueError(f"{invoice['document_filename']} differs from its invoice")
        if any(label.encode("ascii") in pdf for label in labels):
            raise ValueError("Ground-truth labels must not appear in invoice PDFs")

    with (output_dir / "bank_statement.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        csv_rows = list(csv.DictReader(stream))
    expected_rows = list(csv.DictReader(StringIO(_csv_bytes(canonical["transactions"]).decode())))
    if csv_rows != expected_rows:
        raise ValueError("Generated CSV differs from canonical transactions")
    if json.loads((output_dir / "canonical_data.json").read_text()) != canonical:
        raise ValueError("Generated canonical JSON differs from the dataset")
    if json.loads((output_dir / "ground_truth.json").read_text()) != ground_truth:
        raise ValueError("Generated ground truth differs from scenario definitions")
    csv_text = _csv_bytes(canonical["transactions"]).decode()
    if any(label in csv_text for label in labels):
        raise ValueError("Ground-truth labels must not appear in the bank statement")
    validate_dataset(canonical, ground_truth)


def generate_dataset(output_dir: Path, seed: int = DEFAULT_SEED) -> dict[str, int]:
    output_dir = Path(output_dir)
    canonical, ground_truth = _build_dataset(seed)
    invoice_dir = output_dir / "invoices"
    invoice_dir.mkdir(parents=True, exist_ok=True)
    expected = {item["document_filename"] for item in canonical["invoices"]}
    unexpected = {path.name for path in invoice_dir.glob("*.pdf")} - expected
    if unexpected:
        raise ValueError(
            "Unexpected PDF files in generated invoice directory: "
            + ", ".join(sorted(unexpected))
            + ". Move them before regenerating to prevent mixing datasets."
        )
    for invoice in canonical["invoices"]:
        _write_atomically(
            invoice_dir / invoice["document_filename"], _invoice_pdf(invoice)
        )
    _write_atomically(output_dir / "bank_statement.csv", _csv_bytes(canonical["transactions"]))
    _write_atomically(
        output_dir / "canonical_data.json",
        (json.dumps(canonical, indent=2, sort_keys=True) + "\n").encode(),
    )
    _write_atomically(
        output_dir / "ground_truth.json",
        (json.dumps(ground_truth, indent=2, sort_keys=True) + "\n").encode(),
    )
    _validate_artifacts(output_dir, canonical, ground_truth)
    return {
        "vendors": len(canonical["vendors"]),
        "invoices": len(canonical["invoices"]),
        "transactions": len(canonical["transactions"]),
        "scenarios": len(ground_truth),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic LedgerLens data.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    counts = generate_dataset(args.output, seed=args.seed)
    print(
        f"Generated {counts['vendors']} vendors, {counts['invoices']} invoices, "
        f"{counts['transactions']} transactions, and {counts['scenarios']} scenarios "
        f"in {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
