# LedgerLens

LedgerLens is an AI-assisted financial investigation project for the Homingo Hackathon.

## Current status

Phase 1 foundation only: a FastAPI health endpoint, a minimal Next.js page, and a Docker Compose setup for the API and PostgreSQL. The API does not connect to the database yet. Financial logic, document processing, AI, authentication, and business features are not implemented.

## Local development

Requirements: Docker Compose, Node.js 20.9+, and Python 3.12+ (for running backend tests locally).

1. Copy the example environment file:

   ```bash
   cp .env.example .env
   ```

2. Start the API and PostgreSQL:

   ```bash
   docker compose up --build
   ```

3. In another terminal, start the frontend:

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

Open [http://localhost:3000](http://localhost:3000). The API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs), and the health endpoint is `GET /api/v1/health`.

The `.env` values are local development placeholders only. Do not use them in a public or production deployment.

## Backend tests

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`.

Stop the containers with `docker compose down`. The named PostgreSQL volume is retained.
