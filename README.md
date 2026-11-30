# LedgerLens

LedgerLens is an AI-assisted financial investigation project for the Homingo Hackathon.

## Current status

The Phase 1 application foundation, Phase 2 database infrastructure, Phase 3 synthetic evaluation dataset, Phase 4 document upload, Phase 5 extraction API, and Phase 6 deterministic normalization with canonical vendor, invoice, and bank transaction records are implemented. Reconciliation, payment allocations, anomaly detection, AI investigation, and authentication are not implemented.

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

Canonical reads are paginated (`limit` 1–100, default 20; `offset` default 0). Invoice listing accepts `vendor_id`, `invoice_number`, and `currency`; transaction listing accepts `direction`, `currency`, `date_from`, `date_to`, and `source_document_id`. Each canonical record retains its source document and extraction IDs, and each bank transaction retains its CSV row number.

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

5. In another terminal, start the frontend:

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

Open [http://localhost:3000](http://localhost:3000). The API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs). Check application liveness at `GET /health` and PostgreSQL connectivity at `GET /health/db`. The existing versioned endpoint `GET /api/v1/health` is retained.

The database health endpoint executes `SELECT 1`; it returns HTTP 503 with a generic message if the database cannot be reached. The `.env` values are local development placeholders only. Add a private Gemini API key locally when testing invoice structuring; never commit it. Do not use development settings in a public or production deployment.

## Backend tests

```bash
cd backend
python -m pytest
```

Database, upload, and extraction API tests use isolated in-memory SQLite databases; uploads use temporary storage and Gemini calls are mocked. Synthetic data tests use temporary directories. Tests do not connect to PostgreSQL or use production data.

Stop the containers with `docker compose down`. The named PostgreSQL volume is retained.
