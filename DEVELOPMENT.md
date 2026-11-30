# LedgerLens — Development Roadmap

> **Status:** Phases 1–6 are implemented through deterministic normalization and canonical financial records. Reconciliation, investigations, and reporting remain unimplemented.

## Objective

Build a small, reliable financial investigation workflow for one isolated synthetic demo dataset. Establish deterministic financial processing and traceable evidence before adding AI orchestration.

## Planned implementation sequence

Implementation status is shown on each stage; remaining work is planned.

1. **Application foundation — implemented:** FastAPI and Next.js scaffolds, local PostgreSQL Compose service, and health endpoints are in place.
2. **Database foundation and document metadata — implemented:** SQLAlchemy session infrastructure, document/extraction tables, and canonical vendor/invoice/invoice-item/bank-transaction tables are in place. Imports, allocations, investigations, findings, and evidence remain planned.
3. **Synthetic data — implemented:** Run `cd backend && python -m scripts.generate_synthetic_data` to generate deterministic invoices, bank statements, canonical records, and separate ground truth. Tests verify seed reproducibility and scenario relationships.
4. **Document ingestion — implemented:** `POST /api/v1/documents/upload` validates and stores PDF/CSV files, records metadata and SHA-256, rejects duplicate content, and leaves documents in `uploaded` status. `GET /api/v1/documents` and `GET /api/v1/documents/{id}` expose metadata.
5. **Document extraction — implemented:** `POST /api/v1/documents/{id}/extract` parses bank CSVs deterministically and extracts PDF text with PyMuPDF; Gemini structures invoice fields when configured. Pydantic validation, raw/history persistence, and page/row provenance are implemented. OCR remains planned.
6. **Canonical normalization — implemented:** `POST /api/v1/documents/{id}/normalize` creates provenance-linked vendors, invoices, invoice items, and bank transactions from successful extraction records. Normalization is deterministic, uses exact vendor keys, preserves extraction versions, and reports rather than merges duplicate invoices.
7. **Financial services:** Implement deterministic invoice/payment matching, partial and split allocations, unmatched amounts, and duplicate-payment candidates using `Decimal`.
8. **Evidence and review:** Persist candidates with references to existing source records and page/row locations; expose uncertainty and support human review without labeling a candidate as fraud.
9. **Supervised investigation and reporting:** Add LangGraph only after service boundaries are stable. Provide allowlisted tools, validated agent outputs, and reports based on verified database records.
10. **Frontend and evaluation:** Build upload, status, findings, and evidence views; test the end-to-end synthetic workflow and measure false positives as well as detection.
11. **Demo deployment:** Configure and verify the smallest deployment needed for the hackathon. Do not add a worker, Redis, or other infrastructure without a demonstrated requirement.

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
- Evidence references to existing source records and page/row locations.
- Invalid or ambiguous LLM outputs and failed processing stages.
- Database transaction integrity when a multi-record operation fails.
- Investigation/report claims limited to verified findings, with human review for uncertain candidates.

## Scope and completion

Authentication, multi-tenancy, direct banking integrations, payment execution, vector databases, microservices, and Kubernetes are outside the initial MVP. The demo uses synthetic financial data; do not expose real financial documents through an unauthenticated deployment.

A roadmap item is complete only when its code, relevant tests, and directly related documentation are present. The implemented labels describe repository code and tests, not production deployment certification.
