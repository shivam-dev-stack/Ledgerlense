# LedgerLens

LedgerLens is an AI-assisted financial investigation project for the Homingo Hackathon.

## Current status

Phases 1–12A and the initial API-connected dashboard are implemented: the application and database foundation, synthetic evaluation dataset, document upload/extraction, canonical normalization, deterministic reconciliation with audited candidate review, evidence-backed deterministic anomaly detection, the evidence/audit read layer, a bounded LangGraph investigation API with deterministic retrieval of linked financial and reconciliation records, persisted JSON/Markdown investigation reports, and a frontend dashboard reading existing backend API data. The frontend supports document upload/listing, reconciliation run review, anomaly/finding review, and investigation create/list/detail; authentication is not implemented.


## Screenshots

### Dashboard
![LedgerLens Dashboard](docs/screenshots/dashboard.png)

### Document Management
![Document Management](docs/screenshots/documents.png)

### Bank Reconciliation
![Reconciliation](docs/screenshots/reconciliation.png)

### Anomaly Detection
![Anomaly Detection](docs/screenshots/anomalies.png)

### AI Investigations
![AI Investigations](docs/screenshots/investigations.png)

### Settings
![Settings](docs/screenshots/settings.png)

## Generate the synthetic dataset

From `backend/`, install the development dependencies and run:

```bash
pip install -e ".[dev]"
python -m scripts.generate_synthetic_data
```

The default seed is fixed. Override it with `--seed 12345`; choose another output directory with `--output /path/to/output`. The generator creates 10 fictional vendors, 50 invoice PDFs, 200 bank-statement transactions, `canonical_data.json`, and a separate `ground_truth.json` under `backend/data/synthetic/`. The invoice PDFs and CSV contain no ground-truth labels. Generated files are ignored by Git and can be recreated with the same command.

## Document upload and extraction API

Uploads accept PDF invoices (`application/pdf`) and UTF-8 CSV bank statements (`text/csv`, `application/csv`, `application/vnd.ms-excel`, or `text/plain`). Files are limited to 10 MiB by default. Configure `UPLOAD_DIR` and `MAX_UPLOAD_SIZE_BYTES` in `.env`; a relative upload directory is resolved from the backend working directory. Files are stored outside the frontend in generated, non-user-controlled names. API responses contain document metadata only, not filesystem paths or file contents.

The upload endpoint validates the extension, MIME type, PDF signature/structure or CSV header/encoding, and rejects empty or oversized files. Syntactically valid CSV files with malformed data rows are retained so extraction can report those rows instead of rejecting the whole file. Identical file contents return HTTP 409 with the existing document ID rather than creating another record. New uploads remain in `uploaded` status.

With the API running and the synthetic data generated, upload a document and inspect stored metadata:

```bash
curl -F "file=@backend/data/synthetic/invoices/invoice-0001.pdf;type=application/pdf" \
  http://localhost:8000/api/v1/documents/upload
curl -F "file=@backend/data/synthetic/bank_statement.csv;type=text/csv" \
  http://localhost:8000/api/v1/documents/upload
curl "http://localhost:8000/api/v1/documents?limit=20&offset=0"
curl "http://localhost:8000/api/v1/documents/<document-id>"
```

Listing supports `limit` (1–100, default 20) and `offset` (default 0). Document retrieval returns metadata only; no download endpoint is provided.

Run extraction and retrieve its append-only history:

```bash
curl -X POST http://localhost:8000/api/v1/documents/<document-id>/extract
curl -X POST "http://localhost:8000/api/v1/documents/<document-id>/extract?force=true"
curl http://localhost:8000/api/v1/documents/<document-id>/extractions
```

By default, an existing latest extraction is returned instead of repeated work; `force=true` creates a new extraction version. CSV parsing detects common date, narration, debit/credit or signed amount, currency, and reference headers. Signed amounts use negative for debit and positive for credit; separate debit/credit columns take precedence when present. Invalid rows are retained with source line numbers and errors.

Invoice PDFs use PyMuPDF for page text and Gemini for structured field extraction. Configure `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, and `INVOICE_EXTRACTION_PROMPT_VERSION` in `.env`. A missing key or provider outage preserves PDF page text and marks the result `awaiting_ai`. Text-poor or scanned PDFs are marked `needs_ocr`; Tesseract is not integrated. Gemini-derived fields are Pydantic-validated, missing fields remain null, and page citations are checked against the extracted PDF text. Gemini is not used for CSV parsing.

Extraction records preserve raw outputs, validation issues, model/prompt metadata, and source references in PostgreSQL. Re-extraction with `force=true` appends a version rather than overwriting history.

## Canonical normalization

After a document has a `completed` or `partial` extraction, normalize its latest extraction:

```bash
curl -X POST http://localhost:8000/api/v1/documents/<document-id>/normalize
curl "http://localhost:8000/api/v1/invoices?limit=20&offset=0"
curl "http://localhost:8000/api/v1/transactions?direction=debit&limit=20&offset=0"
curl "http://localhost:8000/api/v1/vendors?limit=20&offset=0"
```

Only deterministic, validated extraction fields are used; failed, OCR-required, or AI-pending extractions cannot be normalized. Missing required invoice values and malformed statement rows are reported as skipped results rather than guessed. Legal suffix and case/whitespace normalization uses exact vendor keys only; similar-looking names are not fuzzy-merged. Duplicate invoice keys are returned as candidates and remain separate records.

Amounts are parsed as `Decimal`, stored as `NUMERIC(18,2)`, and values requiring more than two fractional digits are rejected rather than rounded. `INVOICE_TOTAL_TOLERANCE` defaults to `0.01`; subtotal-plus-tax is checked when both values are present. Repeated normalization of the same extraction reuses its canonical records. A newer extraction creates new provenance-linked records and preserves earlier records; review and correction workflows are not implemented yet.

## Payment reconciliation

Run the deterministic reconciliation after invoices and transactions are normalized:

```bash
curl -X POST http://localhost:8000/api/v1/reconciliation/run \
  -H 'Content-Type: application/json' \
  -d '{"date_window_days":30}'
curl "http://localhost:8000/api/v1/reconciliation/runs?limit=20&offset=0"
curl "http://localhost:8000/api/v1/reconciliation/candidates?status=pending&limit=20&offset=0"
curl "http://localhost:8000/api/v1/invoices/<invoice-id>/payments"
curl "http://localhost:8000/api/v1/reconciliation/transactions/<transaction-id>/status"
```

The engine uses exact invoice references first. Vendor identity, exact amount, date proximity, and narration similarity provide supporting candidate evidence; narration similarity alone never causes an allocation. Unique explicit debit references may be automatically allocated. Ambiguous, amount/date-only, currency-conflicting, vendor-conflicting, credit/refund/reversal, and duplicate-reference matches remain unallocated for review. Scores rank candidates and are not probabilities.

Review a candidate using `POST /api/v1/reconciliation/candidates/{candidate_id}/review` with `{"action":"approve"}`, `{"action":"reject"}`, or `{"action":"leave_unmatched"}`. Approval accepts an optional `allocated_amount`; all allocations are checked against both remaining balances inside a transaction. Direct reviewed allocations can be created with `POST /api/v1/reconciliation/allocations`. Decisions are stored in the audit history and original invoices and bank transactions are not modified.

Each run records its algorithm version, status, timestamps, and summary. Repeated runs account for prior allocations and do not duplicate them. The current algorithm is deterministic and designed for the synthetic dataset; manual review remains necessary for uncertain matches.

The synthetic dataset evaluation compares allocated invoice/transaction/amount edges with `canonical_data.json` ground truth. The current conservative baseline achieves 100% allocation precision and 98% recall, with zero false-positive allocations. One intentionally duplicated invoice reference remains for manual review.

The canonical bank transaction schema has no structured `reversal_of` link. Phase 7 therefore excludes credit transactions and descriptions marked as refunds/reversals, but does not persist a formal link from a reversal to its original debit. Reconciliation currently locks all canonical invoice and bank transaction rows for a run; this is appropriate for the isolated demo dataset, but should be narrowed before larger imports.

Canonical reads are paginated (`limit` 1–100, default 20; `offset` default 0). Invoice listing accepts `vendor_id`, `invoice_number`, and `currency`; transaction listing accepts `direction`, `currency`, `date_from`, `date_to`, and `source_document_id`. Each canonical record retains its source document and extraction IDs, and each bank transaction retains its CSV row number.

## Anomaly detection

Run deterministic anomaly rules after reconciliation so that payment allocation and unmatched-payment evidence is available:

```bash
curl -X POST http://localhost:8000/api/v1/anomalies/detect \
  -H 'Content-Type: application/json' \
  -d '{"amount_tolerance":"0.01","minimum_vendor_history":8}'
curl "http://localhost:8000/api/v1/anomalies?status=open&limit=20&offset=0"
curl "http://localhost:8000/api/v1/anomalies?finding_type=duplicate_payment&severity=high"
curl "http://localhost:8000/api/v1/anomalies/runs?limit=20&offset=0"
curl "http://localhost:8000/api/v1/anomalies/<finding-id>"
curl -X PATCH http://localhost:8000/api/v1/anomalies/<finding-id>/status \
  -H 'Content-Type: application/json' \
  -d '{"status":"under_review","reviewer":"operator","note":"Reviewing source records"}'
```

Rules cover exact vendor/invoice-number/currency duplicate invoices, repeated equal-amount debits with the same explicit invoice reference when a later debit remains unallocated, referenced debit excess, supplier-like unmatched debits, unusual allocated payment amounts, persisted over-allocation, and unexplained narration-supported refunds/reversals. `amount_tolerance` is a non-negative `Decimal`; `minimum_vendor_history` requires at least eight prior same-currency allocated payments. The unusual-amount rule uses a historical median and median absolute deviation; when history is insufficient, the run summary reports the reason instead of inventing a baseline. No LLM is used.

Every finding cites actual invoices, transactions, allocations, reconciliation candidates, vendors, documents, or extraction records. Findings are candidates, not fraud verdicts. Status `confirmed` means a reviewer confirmed the discrepancy, not that fraud was established. Status changes are audited; repeated runs deduplicate by rule/version/record IDs, preserve prior evidence and review status, and add a run occurrence snapshot rather than overwriting the finding.

Retrieve paginated source evidence and the audit feed:

```bash
curl "http://localhost:8000/api/v1/anomalies/<finding-id>/evidence?limit=20&offset=0"
curl "http://localhost:8000/api/v1/audit/events?limit=20&offset=0"
curl "http://localhost:8000/api/v1/audit/events?event_type=finding.status_changed&entity_id=<finding-id>"
```

Evidence points to typed canonical/source records and preserves source document hashes and extraction versions when available. PDF citations are stored only when their snippets are verified against the cited page text; missing page references remain unset. CSV evidence retains original row numbers. Evidence rows are append-only through the ORM, and restrictive foreign keys prevent dangling source links.

The audit API assembles events from existing finding status/evidence rows, candidate review events, and reconciliation/detection run records rather than duplicating them into a second event table. It supports `event_type` and `entity_id` filters and returns before/after status, reviewer/note, run summaries, and evidence/source references. This provides application-level traceability, not cryptographic or database-level tamper-proofing; direct database administrators can still alter records.

The Phase 3 ground-truth evaluation detects the four labeled candidate scenarios (duplicate invoice, duplicate payment, amount mismatch, and unmatched supplier-like payment): each has precision 1.00, recall 1.00, and F1 1.00. There are zero false positives and zero false negatives in this dataset. Partial payments, split payments, multi-invoice payments, a clearly matched reversal, similar invoice numbers, equal-amount payments for different invoices, and routine utility debits are retained as negative controls. Overpayment, unusual-payment, and unexplained-refund/reversal metrics are not defined for this dataset because it has no labeled positive examples for those categories; focused rule tests cover their behavior.

Known limitations: unmatched-payment detection requires a reconciliation candidate and explicit supplier/payment/invoice wording, so it intentionally omits routine unmatched debits. Amount-mismatch detection is scoped to an explicit-reference debit that exceeds a fully allocated single invoice; valid partial payments are not flagged. Unusual-payment detection currently evaluates amounts, not timing, and requires sufficient prior allocation history. Transaction evidence includes the source CSV row; a PDF page number is left unset when extraction provenance does not supply one. The canonical schema still has no structured `reversal_of` link; an equal-amount debit with the same explicit reference is treated as an explained reversal, while an unexplained credit is not classified as a refund unless its narration says so. The overpayment rule detects over-allocations already present in stored data; Phase 7 allocation checks prevent creating one through supported APIs.

## Supervised investigation workflow

Investigate existing findings with a bounded, synchronous LangGraph workflow. Gemini produces a structured plan and investigation synthesis; a separate deterministic service builds the persisted financial report. Canonical calculations and the decision to allocate money remain deterministic services and are not performed by the model.

```bash
curl -X POST http://localhost:8000/api/v1/investigations \
  -H 'Content-Type: application/json' \
  -d '{"user_question":"Review this potential duplicate payment","finding_ids":["<finding-id>"]}'
curl "http://localhost:8000/api/v1/investigations?status=completed&limit=20&offset=0"
curl "http://localhost:8000/api/v1/investigations/<investigation-id>"
curl "http://localhost:8000/api/v1/investigations/<investigation-id>/report"
curl "http://localhost:8000/api/v1/investigations/<investigation-id>/report/markdown"
curl "http://localhost:8000/api/v1/audit/events?event_type=investigation.completed"
```

`finding_ids` is optional. When omitted, the planner sees at most the configured number of newest open or under-review findings; it can select only from that catalog. Supplied IDs are validated before the investigation record is created. Before synthesis, the workflow deterministically retrieves linked invoices, bank transactions, allocations, reconciliation runs/candidates, and finding evidence. The planner can additionally invoke allowlisted read-only tools for finding details, evidence, financial-record context, reconciliation records, vendor payment history, and related-transaction comparisons. Empty source context fails as inconclusive rather than producing an evidence-free synthesis. Result sets are bounded, queries use stored finding/evidence links, and the workflow cannot run arbitrary SQL or write canonical financial records.

Reports are Pydantic-validated and must cite evidence IDs or retrieved record IDs for material claims, preserve stored finding statuses, and distinguish observations from possible explanations and unverified hypotheses. The workflow rejects unsupported citations and prohibited fraud verdict assertions. Invalid structured output is retried once with validation feedback; provider failures, invalid outputs, and graph failures are persisted with safe error codes. Investigation lifecycle events are included in the existing audit feed.

Configure `GEMINI_API_KEY`, `INVESTIGATION_MODEL`, and `INVESTIGATION_TIMEOUT_SECONDS`. The investigation model and timeout default to `GEMINI_MODEL` and `GEMINI_TIMEOUT_SECONDS`. `INVESTIGATION_MAX_FINDINGS`, `INVESTIGATION_MAX_TOOL_CALLS`, `INVESTIGATION_MAX_EVIDENCE`, and `INVESTIGATION_GRAPH_RECURSION_LIMIT` bound workflow work. Deterministic context retrieval runs once per selected finding; `INVESTIGATION_MAX_TOOL_CALLS` bounds additional model-planned calls. The create endpoint runs synchronously; there is no queue or background worker, so request latency depends on Gemini and database response times. No LLM is required by tests; provider calls are mocked.

Investigations are stored in PostgreSQL with their question, selected finding links, workflow/model versions, status, timestamps, structured investigation synthesis, execution metadata, and safe error summary. The model receives the user question and retrieved record excerpts; raw prompts and API credentials are not persisted. No finding is automatically confirmed, dismissed, or resolved. Investigation reports are not fraud determinations and require human review.

The first report request for a completed investigation deterministically assembles a report from its persisted synthesis, current linked finding records, and evidence retrieved through the existing evidence service. The JSON report includes findings, current review statuses, evidence citations, source document/page/CSV-row references only when stored, and expected/observed/difference amounts only when supported by stored values. Findings without evidence are marked unverified with an explicit limitation. Report JSON and rendered Markdown are persisted as an immutable version and subsequent requests return the same version; report generation does not make another Gemini call. `GET /report` returns JSON and `GET /report/markdown` returns downloadable Markdown. PDF export is not implemented.

## Local development

Requirements: Docker Compose, Node.js 20.9+, and Python 3.12+ (for running backend tests locally).

1. Copy the example environment file:

   ```bash
   cp .env.example .env
   ```

2. Start PostgreSQL:

   ```bash
   docker compose up -d postgres
   ```

3. Install backend dependencies and apply migrations:

   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   alembic upgrade head
   ```

   On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

4. Start the API from the `backend` directory:

   ```bash
   uvicorn app.main:app --reload
   ```

   Alternatively, from the repository root, `docker compose up --build` starts the API and PostgreSQL. Apply migrations in a second terminal with `docker compose exec backend alembic upgrade head`.

5. In another terminal, configure and start the frontend:

   ```bash
   cd frontend
   npm install
   cp .env.example .env.local
   npm run dev
   ```

Set `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` before starting or building the frontend (default `http://localhost:8000`). Next.js proxies frontend API requests through that configured origin to `/api/v1`, avoiding the need to expose backend CORS access to the browser. Restart the development server after changing the value; production builds must be rebuilt with the desired value. The dashboard reads invoice and bank-transaction totals, reconciliation run summaries, open findings, and recent investigations from the existing paginated endpoints. Reconciliation progress is derived from the latest completed run's stored transaction status counts; it is unavailable until a completed run with those counts exists. The Documents page uses the existing `GET /api/v1/documents` and `POST /api/v1/documents/upload` endpoints to list and upload PDF invoices and CSV bank statements. The Reconciliation page uses existing run, candidate, review, invoice-payment, and transaction-status endpoints. Run summaries are snapshots from completion; candidate review and payment allocation details reflect current records. The API does not expose a run-specific list of unmatched invoice IDs. Candidate scores are rankings, not probabilities. The Anomalies page uses the existing global paginated findings, finding detail, evidence, and status-update endpoints. It surfaces stored evidence and citations; status updates are limited to backend-allowed transitions and retained in review history. A confirmed finding is a reviewer-confirmed discrepancy, not a fraud conclusion. The Investigations page uses the existing synchronous create/list/detail endpoints and displays the persisted workflow synthesis and linked finding evidence. For completed investigations, it also retrieves or creates the immutable JSON report and offers a Markdown download through the existing report endpoints. Reports are clearly labeled as snapshots, finding statuses may differ after generation, and no PDF or report-regeneration control is displayed because the backend exposes neither capability. Create requests wait for backend execution to finish; no client-side progress simulation or polling is used. Workflow errors returned as persisted `failed` investigations are shown on the detail page. File-content validation and the configurable server-side upload size limit remain authoritative. Loading, API error, and empty states are shown explicitly. The isolated `frontend/src/lib/mock-dashboard-data.ts` fixture is no longer imported by the production dashboard.

Open [http://localhost:3000](http://localhost:3000). The API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs). Check application liveness at `GET /health` and PostgreSQL connectivity at `GET /health/db`. The existing versioned endpoint `GET /api/v1/health` is retained.

The database health endpoint executes `SELECT 1`; it returns HTTP 503 with a generic message if the database cannot be reached. The `.env` values are local development placeholders only. Add a private Gemini API key locally when testing invoice structuring; never commit it. Do not use development settings in a public or production deployment.

## Backend tests

```bash
cd backend
python -m pytest
```

Database, upload, and extraction API tests use isolated in-memory SQLite databases; uploads use temporary storage and Gemini calls are mocked. Synthetic data tests use temporary directories. Tests do not connect to PostgreSQL or use production data.

Stop the containers with `docker compose down`. The named PostgreSQL volume is retained.
