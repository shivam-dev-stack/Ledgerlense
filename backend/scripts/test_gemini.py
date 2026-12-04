from time import perf_counter

from google import genai
from google.genai import types

from app.core.config import get_settings
from app.schemas.extraction import InvoiceModelOutput

settings = get_settings()

client = genai.Client(
    api_key=settings.gemini_api_key.get_secret_value(),
    http_options=types.HttpOptions(timeout=60000),
)

try:
    start = perf_counter()

    response = client.models.generate_content(
        model=settings.gemini_model,
        contents="""
        Extract this invoice:
        Supplier: Emberfield Safety Goods
        Invoice number: ESG-2026-0001
        Invoice date: 2026-02-26
        Due date: 2026-03-28
        Description: protective gloves
        Quantity: 1
        Unit price: 14018.60 INR
        Line total: 14018.60 INR
        Tax: 2523.35 INR
        Total: 16541.95 INR
        """,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=InvoiceModelOutput.model_json_schema(),
        ),
    )

    print("Model:", settings.gemini_model)
    print("Latency:", round(perf_counter() - start, 2), "seconds")
    print("Response:", response.text)

except Exception as exc:
    print("Error:", type(exc).__name__)
    print("Details:", str(exc))

finally:
    client.close()