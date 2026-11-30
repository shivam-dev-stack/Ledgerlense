# LedgerLens

LedgerLens is an AI-assisted financial investigation project for the Homingo Hackathon.

## Current status

The Phase 1 application foundation, Phase 2 database infrastructure, Phase 3 synthetic evaluation dataset, and Phase 4 document metadata/upload API are in place. Financial domain models, document extraction, reconciliation, AI, authentication, and other business workflows are not implemented.

## Generate the synthetic dataset

From `backend/`, install the development dependencies and run:

```bash
pip install -e ".[dev]"
python -m scripts.generate_synthetic_data
```

The default seed is fixed. Override it with `--seed 12345`; choose another output directory with `--output /path/to/output`. The generator creates 10 fictional vendors, 50 invoice PDFs, 200 bank-statement transactions, `canonical_data.json`, and a separate `ground_truth.json` under `backend/data/synthetic/`. The invoice PDFs and CSV contain no ground-truth labels. Generated files are ignored by Git and can be recreated with the same command.

## Document upload API

Uploads accept PDF invoices (`application/pdf`) and UTF-8 CSV bank statements (`text/csv`, `application/csv`, `application/vnd.ms-excel`, or `text/plain`). Files are limited to 10 MiB by default. Configure `UPLOAD_DIR` and `MAX_UPLOAD_SIZE_BYTES` in `.env`; a relative upload directory is resolved from the backend working directory. Files are stored outside the frontend in generated, non-user-controlled names. API responses contain document metadata only, not filesystem paths or file contents.

The upload endpoint validates the extension, MIME type, PDF signature/structure or CSV structure, and rejects empty or oversized files. It does not extract PDF text or parse bank transactions. Identical file contents return HTTP 409 with the existing document ID rather than creating another record. New uploads remain in `uploaded` status.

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

The database health endpoint executes `SELECT 1`; it returns HTTP 503 with a generic message if the database cannot be reached. The `.env` values are local development placeholders only. Do not use them in a public or production deployment.

## Backend tests

```bash
cd backend
python -m pytest
```

Database and document API tests use isolated in-memory SQLite databases; uploads use temporary storage. Synthetic data tests use temporary directories. Tests do not connect to PostgreSQL or use production data.

Stop the containers with `docker compose down`. The named PostgreSQL volume is retained.
