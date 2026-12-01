# LedgerLens — Database Design

> **Status:** SQLAlchemy Base/session infrastructure, document metadata/extractions, canonical financial records, reconciliation, deterministic anomaly detection, evidence/audit APIs, persisted investigations, and versioned investigation reports are implemented. A user-facing report dashboard remains conceptual.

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
| Payment allocation | Amount applied between one invoice and one bank transaction (**implemented**) |
| Reconciliation run | Versioned execution status, summary, and error metadata (**implemented**) |
| Reconciliation candidate | Ranked match proposal, reasons, ambiguity warnings, and status (**implemented**) |
| Candidate review event | Append-only approval, rejection, or unmatched decision (**implemented**) |
| Anomaly detection run | Versioned rule-set execution status, summary, and error metadata (**implemented**) |
| Investigation | Request, scope, structured report, status, and lifecycle metadata (**implemented**) |
| Investigation report version | Immutable structured JSON and Markdown snapshot generated from a completed investigation (**implemented**) |
| Finding | A potential discrepancy and its review status, not a fraud verdict (**implemented**) |
| Evidence | Typed references to existing source records and provenance (**implemented**) |
| Finding occurrence | Append-only link between a detection run and finding with a context snapshot (**implemented**) |
| Finding status event | Append-only human review decision history (**implemented**) |
| Investigation audit event | Audit-feed projection of investigation lifecycle records; no separate event table |

Except where marked implemented, these are logical responsibilities only. Consolidating or separating future physical tables requires implementation evidence and migrations.

## Implemented document metadata

The `documents` table stores a UUID, sanitized original filename, generated storage key, document type, file size, MIME type, SHA-256 hash, processing status, and creation/update timestamps. It enforces positive size, allowed type/status values, unique hashes, and unique storage keys. Indexes support creation-time listing, type/date filtering, and status filtering. File bytes remain in local filesystem storage. New records use `uploaded` status.

The `document_extractions` table references its document and stores a UUID, positive per-document version, extraction status, raw JSON/JSONB output, JSON/JSONB validation errors, extraction timestamp, and creation timestamp. A unique document/version constraint and history index support append-only extraction history. Re-extraction creates a new version; no API updates or deletes prior extraction records.

## Implemented canonical financial records

`vendors` stores the original display name and a unique deterministic matching key. Normalization folds Unicode, case, and whitespace and removes recognized trailing legal suffixes; only exact keys are reused. It does not fuzzy-merge similar names.

`invoices` stores normalized invoice number, dates, currency, optional subtotal/tax, total, vendor, and source document/extraction IDs. The extraction ID is unique so one invoice extraction can be normalized only once. A non-unique vendor/number/currency index supports duplicate-candidate lookup; duplicate invoices are retained and reported, not merged. `invoice_items` stores optional line values related to the invoice.

`bank_transactions` stores positive amounts with explicit debit/credit direction and retains the source document, extraction, and CSV row number. The `(extraction_id, source_row_number)` unique constraint is the normalization idempotency key. Refunds and reversals remain separate rows; links to original transactions are not implemented.

## Implemented reconciliation records

`reconciliation_runs` stores `running`, `completed`, or `failed` status, timestamps, algorithm version, a summary, and error type metadata. `reconciliation_candidates` stores each invoice/transaction proposal, the rule and reasons, a 0–100 ranking score (not a probability), ambiguity warnings, and review status. Unmatched debit transactions are represented by candidates without an invoice.

`payment_allocations` is the many-to-many invoice/transaction join with `NUMERIC(18,2)`, currency, allocation type, run ID, and timestamp. Positive amounts and known allocation types are constrained in the database. `candidate_review_events` records approval, rejection, and leave-unmatched decisions; review events are not overwritten.

Matching is deterministic. A unique explicit invoice reference may be automatically allocated; vendor/amount/date candidates remain for human review. Description similarity is supporting evidence only. Duplicate invoice references, currency/vendor conflicts, credits/refunds/reversals, and underfunded multi-invoice matches are not automatically allocated. Excess transaction balances remain unapplied.

Invoice payment status and bank transaction allocation status are calculated from current allocation totals and pending review candidates; neither is written back onto canonical invoice or transaction records. The engine serializes changes by locking invoice and transaction rows before checking aggregate allocation limits.

## Implemented anomaly records and evidence

`anomaly_detection_runs` records the rule-set version, status, timestamps, summary, and error type. `findings` stores the candidate type, severity, review status, rule identity/version, stable deduplication key, initial evidence summary, and optional links to vendor, invoice, bank transaction, and reconciliation run. Findings are never described as fraud verdicts.

`finding_evidence` contains one typed foreign-key reference per evidence row. It can cite a vendor, invoice, transaction, allocation, source document, extraction, reconciliation candidate/run, or detection run. It preserves the relevant field, expected/observed values, and CSV row number for transaction evidence; verified PDF page citations may include the exact quoted snippet. Missing page provenance remains unset. Source-document SHA-256 and extraction-version snapshots are retained when available. Database constraints require exactly one populated source reference and require that the source type agrees with its foreign-key column. Restrictive foreign keys prevent dangling evidence IDs.

`finding_occurrences` records each run that redetects a finding and preserves that run's context snapshot. Repeated detection uses a stable hash of finding type, rule ID/version, and relevant record IDs; it does not overwrite the original finding, its evidence, or its review status. Dismissed findings remain dismissed. `finding_status_events` records reviewer, prior/new status, optional note, and timestamp. Allowed transitions are checked in the service inside a write transaction. Evidence rows are immutable through SQLAlchemy ORM updates/deletes; this is an application safeguard, not cryptographic or database-administrator-proof protection.

`GET /api/v1/anomalies/{finding_id}/evidence` returns paginated evidence. `GET /api/v1/audit/events` derives a paginated, filterable activity feed from finding creation/status/evidence, candidate review events, and completed/failed reconciliation and detection runs. It does not duplicate those records into another event table. The audit response avoids local paths and raw exception messages; run failures expose only the stored error type.

## Implemented investigation records

`investigations` stores the request question, `running`/`completed`/`failed` status, workflow version, model name, structured report, execution metadata, safe error summary, and lifecycle timestamps. `investigation_findings` is a normalized many-to-many association with restrictive foreign keys; it records the findings selected for the investigation without copying canonical financial data into JSON.

The API persists the running record before invoking the bounded, synchronous LangGraph workflow and then persists its terminal result. The report is stored as structured JSON/JSONB; execution metadata records bounded workflow progress and tool/evidence counts. Provider credentials and raw prompts are not persisted. The audit API projects `investigation.created` and `investigation.completed`/`investigation.failed` from investigation rows; there is intentionally no duplicate audit-event table. This is application-level auditability, not cryptographic tamper protection.

Investigation facts remain references to existing findings, evidence, and canonical records. Material report claims must cite IDs present in retrieved data, and the workflow rejects unknown references and prohibited fraud verdict assertions. Investigations do not update canonical records, allocations, or finding review status.

`investigation_report_versions` stores a positive version number, generation timestamp, structured JSON/JSONB report, and rendered Markdown. A unique investigation/version constraint and restrictive foreign key retain each report snapshot. The application treats versions as immutable. The report service generates the first version on demand for a completed investigation, then returns that persisted version on later JSON or Markdown requests. Report assembly is deterministic and does not invoke Gemini; it uses the stored investigation synthesis, current linked finding statuses, and evidence retrieved through the existing audit/evidence service. It records only page and row citations that are present in stored evidence. Evidence gaps and unsupported source claims are surfaced as report limitations instead of being filled in.

`investigation.report_generated` is projected into the existing audit feed from report-version records. No separate audit-event table is introduced. Reports do not change canonical financial records or finding review decisions. PDF export is not implemented.

The deterministic rules cover exact duplicate-invoice keys; repeated equal-amount debits with the same explicit invoice reference when a later debit remains unallocated; an explicitly referenced single-invoice debit whose amount exceeds the fully allocated invoice; supplier-like unmatched debits; unusual allocated payment amounts based on prior same-currency vendor median/MAD; persisted aggregate over-allocation; and narration-supported unexplained refunds/reversals. The unusual-amount rule requires at least eight prior payments by default and reports insufficient history in the run summary. No rule uses Gemini or LangGraph.

The dataset evaluation labels only duplicate invoices, duplicate supplier payment, amount mismatch, and unmatched supplier-like payment. Each has 1.00 precision, recall, and F1 on the current synthetic data, with no false positives. Partial/split/multi-invoice payments, a clearly matched reversal, similar invoice numbers, equal-amount payments for different invoices, and utility debits are negative controls. Metrics for overpayment, unusual payment, and unexplained refund/reversal are undefined on this dataset because it contains no labeled positive examples for those categories.

Normalization accepts only `completed` or `partial` extractions. It preserves canonical rows from previous extraction versions. A newer extraction version creates a separate provenance set rather than updating the previous rows; review and correction APIs are not implemented. Canonical monetary amounts use `NUMERIC(18,2)` and normalization rejects amounts with more than two fractional digits rather than rounding. `INVOICE_TOTAL_TOLERANCE` defaults to `0.01`; subtotal/tax consistency is checked when both values are available.

## Relationships

- A document can produce multiple extracted records. Each invoice PDF extraction produces at most one canonical invoice; each bank statement extraction may produce multiple transaction rows.
- A vendor can be associated with multiple invoices. Bank transactions do not acquire a vendor identity until future matching logic establishes one.
- An invoice can have multiple payment allocations; a bank transaction can also have multiple allocations. The allocation entity represents this many-to-many relationship and stores its own amount and currency.
- Investigations can produce multiple findings; findings can cite multiple evidence records.
- Evidence must refer to existing documents, invoices, transactions, or other stored source records. Preserve page numbers, CSV row numbers, relevant fields, and source values where available.
- Refunds and reversals remain distinct bank transactions and should refer to their original transaction when the relationship is known. Do not overwrite or delete the original transaction.

## Financial integrity requirements

- Use Python `Decimal` in services and PostgreSQL `NUMERIC(18,2)` for canonical and allocation amounts. Preserve currency and reject unsupported precision rather than rounding. Currencies requiring more than two fractional digits need a schema change before their amounts can be safely normalized.
- Define rounding explicitly wherever it is needed. Never silently round or convert money through binary floating point.
- Preserve debit/credit direction and distinguish payments, refunds, and reversals. Matching must consider direction.
- Store allocation amounts explicitly. An allocation must not exceed the source transaction's available amount or the invoice's outstanding amount. Keep unmatched or excess amounts visible as discrepancy candidates; do not silently discard them or force a match.
- Apply allocation changes in a database transaction. The reconciliation service locks invoice and transaction rows in a stable order before checking aggregate balances; SQLite tests use an immediate write transaction. A failure must not leave partial allocations.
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

Validate extraction and reconciliation request payloads with Pydantic before persistence or use. Invalid or ambiguous extraction is rejected or routed for human review, not silently promoted to canonical financial data.

Reconciliation results and anomaly findings are candidates. Persist their basis, communicate uncertainty, and retain human review outcomes. A `confirmed` finding status records that a reviewer confirmed the discrepancy; it is not a fraud determination. Reports must be generated from verified stored records and must not state that suspected activity is confirmed fraud.

## Schema changes

Represent every schema change with an Alembic migration. Reconciliation is revision `d7b3a5f41c20`; anomaly detection, findings, evidence, occurrences, and review events are revision `e2f8c1a94b70`; extended evidence provenance and source references are revision `f5a97d13c240`; investigation persistence is revision `a0bd124fe632`; persisted report versions are revision `b4c8d2f1906a`. Do not apply manual production database changes.