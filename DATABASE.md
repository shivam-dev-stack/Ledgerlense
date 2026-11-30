# LedgerLens — Database Design

> **Status:** The repository now has SQLAlchemy Base/session infrastructure and an empty initial Alembic migration. The entities and requirements below are conceptual; no financial/domain tables have been created.

## Purpose and boundaries

PostgreSQL is the source of truth for canonical financial records, reconciliation results, investigation findings, and review history. Store original documents in controlled file storage; persist their metadata, hashes, and references in PostgreSQL.

This document describes conceptual entities and invariants. It does not prescribe final column names or claim that tables, constraints, or migrations exist.

## Conceptual entities

| Entity | Purpose |
|---|---|
| Document | Original PDF/CSV metadata, content hash, storage reference, processing status, and source identity |
| Import | Import attempt and source context, including retry/idempotency identity |
| Extraction | Raw model output, model metadata, validation outcome, and later corrections |
| Vendor | Normalized supplier identity |
| Invoice | Typed invoice fields, amount, currency, vendor, and source document |
| Invoice item | Optional structured invoice line items |
| Bank transaction | Typed transaction date, reference, description, amount, currency, direction, and source row |
| Payment allocation | Amount applied between one invoice and one bank transaction |
| Investigation | Request, scope, status, and lifecycle metadata |
| Finding | A potential discrepancy and its review status, not a fraud verdict |
| Evidence | References to existing source records and page/row/field provenance |
| Investigation event | Append-oriented record of important workflow and review events |

These are logical responsibilities. Consolidating or separating physical tables requires implementation evidence and migrations.

## Relationships

- A document can produce multiple extracted records and may contain multiple invoices or transaction rows.
- A vendor can be associated with multiple invoices and bank transactions.
- An invoice can have multiple payment allocations; a bank transaction can also have multiple allocations. The allocation entity represents this many-to-many relationship and stores its own amount and currency.
- Investigations can produce multiple findings; findings can cite multiple evidence records.
- Evidence must refer to existing documents, invoices, transactions, or other stored source records. Preserve page numbers, CSV row numbers, relevant fields, and source values where available.
- Refunds and reversals remain distinct bank transactions and should refer to their original transaction when the relationship is known. Do not overwrite or delete the original transaction.

## Financial integrity requirements

- Use Python `Decimal` in services and PostgreSQL `NUMERIC` for canonical monetary columns. Preserve currency and select numeric precision appropriate to supported currencies; do not assume two decimal places for every currency.
- Define rounding explicitly wherever it is needed. Never silently round or convert money through binary floating point.
- Preserve debit/credit direction and distinguish payments, refunds, and reversals. Matching must consider direction.
- Store allocation amounts explicitly. An allocation must not exceed the source transaction's available amount or the invoice's outstanding amount. Keep unmatched or excess amounts visible as discrepancy candidates; do not silently discard them or force a match.
- Apply invoice, transaction, and allocation changes that form one operation in a database transaction. A failure must not leave partial allocations.
- Use foreign keys and appropriate uniqueness constraints. Candidate matches and matching scores are not proof of fraud.
- Keep canonical financial fields in typed relational columns. Use JSON/JSONB only for flexible metadata and preserved raw extraction details, not as the sole store for canonical amounts or identities.

## Idempotent ingestion and provenance

- Validate actual file content as well as extension and size; filenames are not proof of type.
- Compute a content hash for source-document identity. Use an import/row identity in addition to the hash where needed to distinguish a retry from a distinct statement import.
- Retrying the same upload or import must not create duplicate canonical documents, invoices, or transaction rows. Do not silently merge distinct source records just because descriptions or amounts match.
- Preserve original files and raw extraction output. Record model identifier and extraction time; corrections or reprocessing results must not overwrite the historical extraction.
- Keep document, invoice, transaction, import-row, page, and field references stable enough that findings can be independently verified.

## Validation and review

Validate extraction and investigation payloads with Pydantic before persistence or use. Invalid or ambiguous extraction is rejected or routed for human review, not silently promoted to canonical financial data.

Anomaly results are candidates. Persist their basis and evidence, communicate uncertainty, and retain human review outcomes and investigation history. Reports must be generated from verified stored records and must not state that suspected activity is confirmed fraud.

## Schema changes

Define future SQLAlchemy 2.x domain models and represent every schema change with an Alembic migration. The current initial migration intentionally creates no domain tables. Do not treat this conceptual design as an existing schema or apply manual production database changes.