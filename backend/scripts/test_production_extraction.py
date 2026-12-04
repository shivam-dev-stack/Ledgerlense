from time import perf_counter

from app.core.config import get_settings
from app.integrations.gemini_invoice import extract_invoice_json

settings = get_settings()

pages = [
    {
        "page_number": 1,
        "text": """
SUPPLIER INVOICE
Supplier: Emberfield Safety Goods
Invoice number: ESG-2026-0001
Invoice date: 2026-02-26
Due date: 2026-03-28
Bill to: Northstar Workshop Group (Synthetic Demo)

Description
Qty
Unit price (INR)
Line total (INR)

protective gloves
1
14018.60
14018.60

Subtotal
INR 14018.60

Tax (18.00%)
INR 2523.35

Total due
INR 16541.95

Synthetic demonstration document.
"""
    }
]

start = perf_counter()

try:
    result = extract_invoice_json(
        pages=pages,
        settings=settings,
    )

    print("Model:", settings.gemini_model)
    print("Latency:", round(perf_counter() - start, 2), "seconds")
    print("Production extraction response:")
    print(result)

except Exception as exc:
    print("Error:", type(exc).__name__, str(exc))