# LedgerLens — Development Roadmap

> **Status:** Phases 1–9 are implemented through deterministic reconciliation, evidence-backed anomaly detection, and auditable evidence retrieval. AI investigations, reporting, and authentication remain unimplemented.

## Objective

Build a small, reliable financial investigation workflow for one isolated synthetic demo dataset. Establish deterministic financial processing and traceable evidence before adding AI orchestration.

## Planned implementation sequence

Implementation status is shown on each stage; remaining work is planned.

1. **Application foundation — implemented:** FastAPI and Next.js scaffolds, local PostgreSQL Compose service, and health endpoints are in place.
2. **Database foundation and document metadata — implemented:** SQLAlchemy session infrastructure, document/extraction tables, canonical vendor/invoice/invoice-item/bank-transaction tables, reconciliation records, and anomaly finding/evidence records are in place. Investigations remain planned.
3. **Synthetic data — implemented:** Run `cd backend && python -m scripts.generate_synthetic_data` to generate deterministic invoices, bank statements, canonical records, and separate ground truth. Tests verify seed reproducibility and scenario relationships.
4. **Document ingestion — implemented:** `POST /api/v1/documents/upload` validates and stores PDF/CSV files, records metadata and SHA-256, rejects duplicate content, and leaves documents in `uploaded` status. `GET /api/v1/documents` and `GET /api/v1/documents/{id}` expose metadata.
5. **Document extraction — implemented:** `POST /api/v1/documents/{id}/extract` parses bank CSVs deterministically and extracts PDF text with PyMuPDF; Gemini structures invoice fields when configured. Pydantic validation, raw/history persistence, and page/row provenance are implemented. OCR remains planned.
6. **Canonical normalization — implemented:** `POST /api/v1/documents/{id}/normalize` creates provenance-linked vendors, invoices, invoice items, and bank transactions from successful extraction records. Normalization is deterministic, uses exact vendor keys, preserves extraction versions, and reports rather than merges duplicate invoices.
7. **Financial reconciliation — implemented:** Versioned deterministic matching, many-to-many allocations, partial/split and multi-invoice payments, unmatched balances, duplicate candidates, and refund/reversal safeguards. Explicit unambiguous invoice references may auto-allocate; other candidates await human review. Amounts use `Decimal` and writes lock the affected records transactionally.
8. **Anomaly detection engine — implemented:** Versioned deterministic rules create findings with typed evidence references, run occurrences, and audited status transitions. Repeated runs preserve prior context and review decisions. The synthetic dataset achieves 1.00 precision/recall/F1 for its four labeled anomaly categories with zero false positives; categories without labeled positives are reported as not evaluable.
9. **Evidence and audit layer — implemented:** Finding evidence carries typed record links, document-hash/extraction-version snapshots, verified PDF page citations, and CSV row provenance. Paginated evidence and filtered audit APIs project the existing finding, review, candidate, and run records; evidence rows are append-only through the ORM.
10. **Supervised investigation and reporting:** Add LangGraph only after service boundaries are stable. Provide allowlisted tools, validated agent outputs, and reports based on verified database records.
11. **Frontend and evaluation:** Build upload, status, findings, and evidence views; extend the synthetic dataset to measure categories not labeled in the current ground truth.
12. **Demo deployment:** Configure and verify the smallest deployment needed for the hackathon. Do not add a worker, Redis, or other infrastructure without a demonstrated requirement.

## Financial and data integrity gates

- Use Python `Decimal` and PostgreSQL `NUMERIC` for canonical monetary values; preserve currency and define rounding explicitly.
- Model invoice-to-transaction allocation as many-to-many with explicit allocation amounts. Apply related writes in database transactions.
- Keep debit/credit direction and refunds/reversals distinguishable. Do not silently drop excess, unmatched, or reversed amounts.
- Make upload retries idempotent by content hash and normalization retries idempotent per extraction and source row. New extraction versions preserve older canonical records rather than silently overwriting them.
- Preserve original documents, raw extraction responses, model metadata, corrections, and evidence provenance.
- Treat reconciliation scores as candidate rankings. Identical amounts alone do not prove duplicate payment.
- Keep AI-generated calculations non-authoritative; validate model outputs with Pydantic and ground reports in verified records.
- Use allowlisted agent tools. Agents must not execute arbitrary SQL or modify canonical financial records.

## Minimum test priorities

Use synthetic records with known expected outcomes. Keep financial services testable without an LLM.

- Monetary parsing, currency handling, and explicit rounding.
- Idempotent PDF/CSV ingestion and invalid-file handling.
- Invoice normalization and transaction direction.
- Exact matches, partial/split payments, unmatched amounts, and amount mismatches.
- Duplicate-payment candidates, including negative cases for repeated amounts, refunds, and reversals.
- Reconciliation precision/recall against synthetic allocation ground truth; count false-positive allocations separately.
- Evidence references to existing source records and page/row locations.
- Invalid or ambiguous LLM outputs and failed processing stages.
- Database transaction integrity when a multi-record operation fails.
- Investigation/report claims limited to verified findings, with human review for uncertain candidates.

## Scope and completion

Authentication, multi-tenancy, direct banking integrations, payment execution, vector databases, microservices, and Kubernetes are outside the initial MVP. The demo uses synthetic financial data; do not expose real financial documents through an unauthenticated deployment.

A roadmap item is complete only when its code, relevant tests, and directly related documentation are present. The implemented labels describe repository code and tests, not production deployment certification.
