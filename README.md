# LedgerLens

LedgerLens is an AI-assisted financial investigation project for the Homingo Hackathon.

## Current status

The Phase 1 application foundation, Phase 2 database infrastructure, and Phase 3 synthetic evaluation dataset are in place. Domain models, financial logic, document extraction, reconciliation, AI, authentication, and business features are not implemented.

## Generate the synthetic dataset

From `backend/`, install the development dependencies and run:

```bash
pip install -e ".[dev]"
python -m scripts.generate_synthetic_data
```

The default seed is fixed. Override it with `--seed 12345`; choose another output directory with `--output /path/to/output`. The generator creates 10 fictional vendors, 50 invoice PDFs, 200 bank-statement transactions, `canonical_data.json`, and a separate `ground_truth.json` under `backend/data/synthetic/`. The invoice PDFs and CSV contain no ground-truth labels. Generated files are ignored by Git and can be recreated with the same command.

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

Database health tests use an isolated in-memory SQLite database and a simulated connection failure; synthetic data tests use temporary directories. Tests do not connect to PostgreSQL or use production data.

Stop the containers with `docker compose down`. The named PostgreSQL volume is retained.
