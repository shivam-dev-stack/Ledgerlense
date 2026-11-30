# LedgerLens — Database Design

> **Status:** SQLAlchemy Base/session infrastructure, document metadata/extractions, and canonical vendor, invoice, invoice-item, and bank-transaction tables are implemented. Payment allocations, investigations, findings, and evidence remain conceptual.

## Purpose and boundaries

PostgreSQL is the source of truth for canonical financial records, reconciliation results, investigation findings, and review history. Store original documents in controlled file storage; persist their metadata, hashes, and references in PostgreSQL.

Except where noted as implemented, this document describes conceptual entities and invariants and does not claim that their tables, constraints, or migrations exist.

## Conceptual entities

| Entity | Purpose |
|---|---|
| Document | Original PDF/CSV metadata, content hash, storage reference, processing status, and source identity (**implemented**) |
| Import | Import attempt and source context, including retry/idempotency identity |
| Extraction | Raw model output, model metadata, validation outcome, and later corrections (**implemented as append-only document extraction records**) |
| Vendor | Normalized supplier identity (**implemented**) |
| Invoice | Typed invoice fields, amount, currency, vendor, and source document (**implemented**) |
| Invoice item | Optional structured invoice line items (**implemented**) |
| Bank transaction | Typed transaction date, reference, description, amount, currency, direction, and source row (**implemented**) |
| Payment allocation | Amount applied between one invoice and one bank transaction |
| Investigation | Request, scope, status, and lifecycle metadata |
| Finding | A potential discrepancy and its review status, not a fraud verdict |
| Evidence | References to existing source records and page/row/field provenance |
| Investigation event | Append-oriented record of important workflow and review events |

Except where marked implemented, these are logical responsibilities only. Consolidating or separating future physical tables requires implementation evidence and migrations.

## Implemented document metadata

The `documents` table stores a UUID, sanitized original filename, generated storage key, document type, file size, MIME type, SHA-256 hash, processing status, and creation/update timestamps. It enforces positive size, allowed type/status values, unique hashes, and unique storage keys. Indexes support creation-time listing, type/date filtering, and status filtering. File bytes remain in local filesystem storage. New records use `uploaded` status.

The `document_extractions` table references its document and stores a UUID, positive per-document version, extraction status, raw JSON/JSONB output, JSON/JSONB validation errors, extraction timestamp, and creation timestamp. A unique document/version constraint and history index support append-only extraction history. Re-extraction creates a new version; no API updates or deletes prior extraction records.

## Implemented canonical financial records

`vendors` stores the original display name and a unique deterministic matching key. Normalization folds Unicode, case, and whitespace and removes recognized trailing legal suffixes; only exact keys are reused. It does not fuzzy-merge similar names.

`invoices` stores normalized invoice number, dates, currency, optional subtotal/tax, total, vendor, and source document/extraction IDs. The extraction ID is unique so one invoice extraction can be normalized only once. A non-unique vendor/number/currency index supports duplicate-candidate lookup; duplicate invoices are retained and reported, not merged. `invoice_items` stores optional line values related to the invoice.

`bank_transactions` stores positive amounts with explicit debit/credit direction and retains the source document, extraction, and CSV row number. The `(extraction_id, source_row_number)` unique constraint is the normalization idempotency key. Refunds and reversals remain separate rows; links to original transactions are not implemented.

Normalization accepts only `completed` or `partial` extractions. It preserves canonical rows from previous extraction versions. A newer extraction version creates a separate provenance set rather than updating the previous rows; review and correction APIs are not implemented. Canonical monetary amounts use `NUMERIC(18,2)` and normalization rejects amounts with more than two fractional digits rather than rounding. `INVOICE_TOTAL_TOLERANCE` defaults to `0.01`; subtotal/tax consistency is checked when both values are available.

## Relationships

- A document can produce multiple extracted records. Each invoice PDF extraction produces at most one canonical invoice; each bank statement extraction may produce multiple transaction rows.
- A vendor can be associated with multiple invoices. Bank transactions do not acquire a vendor identity until future matching logic establishes one.
- An invoice can have multiple payment allocations; a bank transaction can also have multiple allocations. The allocation entity represents this many-to-many relationship and stores its own amount and currency.
- Investigations can produce multiple findings; findings can cite multiple evidence records.
- Evidence must refer to existing documents, invoices, transactions, or other stored source records. Preserve page numbers, CSV row numbers, relevant fields, and source values where available.
- Refunds and reversals remain distinct bank transactions and should refer to their original transaction when the relationship is known. Do not overwrite or delete the original transaction.

## Financial integrity requirements

- Use Python `Decimal` in services and PostgreSQL `NUMERIC(18,2)` for Phase 6 monetary columns. Preserve currency and reject unsupported precision rather than rounding. Currencies requiring more than two fractional digits need a schema change before their amounts can be safely normalized.
- Define rounding explicitly wherever it is needed. Never silently round or convert money through binary floating point.
- Preserve debit/credit direction and distinguish payments, refunds, and reversals. Matching must consider direction.
- Store allocation amounts explicitly. An allocation must not exceed the source transaction's available amount or the invoice's outstanding amount. Keep unmatched or excess amounts visible as discrepancy candidates; do not silently discard them or force a match.
- Apply invoice, transaction, and allocation changes that form one operation in a database transaction. A failure must not leave partial allocations.
- Use foreign keys and appropriate uniqueness constraints. Candidate matches and matching scores are not proof of fraud.
- Keep canonical financial fields in typed relational columns. Use JSON/JSONB only for flexible metadata and preserved raw extraction details, not as the sole store for canonical amounts or identities.

## Idempotent ingestion and provenance

- Validate actual file content as well as extension and size; filenames are not proof of type.
- Compute a content hash for source-document identity. Use an import/row identity in addition to the hash where needed to distinguish a retry from a distinct statement import.
- The upload API stores files in configured local storage, records metadata, and rejects duplicate content hashes. Extraction preserves PDF text and CSV row data separately from validated invoice fields or parsed statement rows; normalization promotes eligible validated fields into the canonical tables above.
- Retrying normalization of the same extraction is idempotent through unique extraction and extraction/row constraints. A newer extraction version is preserved separately. Do not silently merge distinct source records just because descriptions or amounts match.
- Preserve original files and raw extraction output. Record model identifier and extraction time; corrections or reprocessing results must not overwrite the historical extraction.
- Keep document, invoice, transaction, import-row, page, and field references stable enough that findings can be independently verified.

## Validation and review

Validate extraction and investigation payloads with Pydantic before persistence or use. Invalid or ambiguous extraction is rejected or routed for human review, not silently promoted to canonical financial data.

Anomaly results are candidates. Persist their basis and evidence, communicate uncertainty, and retain human review outcomes and investigation history. Reports must be generated from verified stored records and must not state that suspected activity is confirmed fraud.

## Schema changes

Represent every schema change with an Alembic migration. The initial migration remains empty; later migrations create document metadata/extraction tables and canonical vendor/invoice/invoice-item/bank-transaction tables. Payment allocation, investigation, finding, and evidence tables remain unimplemented. Do not treat conceptual entities as existing schema or apply manual production database changes.