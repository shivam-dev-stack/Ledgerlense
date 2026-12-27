# LedgerLens

**AI-Powered Financial Investigation Platform**

LedgerLens transforms financial documents and bank statements into structured financial data, reconciled transactions, anomaly findings, and evidence-backed investigation reports.

Built with a deterministic financial processing engine and AI-assisted investigation workflows.

## Overview

Financial investigations often require manually reviewing invoices, bank statements, payment records, and transaction histories.

LedgerLens brings these workflows together in one platform.

Upload financial documents, extract and normalize their data, reconcile payments, detect anomalies, and investigate suspicious or unexplained financial activity with traceable evidence.

**Core principle:** AI assists financial investigations, but financial calculations, reconciliation decisions, and evidence validation remain deterministic.

## Application Screenshots

### Dashboard

![LedgerLens Dashboard](docs/screenshots/dashboard.png)

### Document Management

![Document Management](docs/screenshots/documents.png)

### Bank Reconciliation

![Bank Reconciliation](docs/screenshots/reconcilliation.png)

### Anomaly Detection

![Anomaly Detection](docs/screenshots/anomalies.png)

### AI Investigations

![AI Investigations](docs/screenshots/investigations.png)

### Settings

![Settings](docs/screenshots/settings.png)

### text-extraction
![text-extraction](docs/screenshots/text-extracted.png)

### Bank-dashboard
![Bank-dashboard](docs/screenshots/csv-dashboard.png)

## Key Features

### 1. Document Intelligence
- Upload PDF invoices and CSV bank statements.
- Extract structured invoice information using Gemini.
- Parse bank statement data deterministically.
- Preserve extraction history and source references.
- Validate extracted fields before normalization.
- Track processing and extraction status.

### 2. Canonical Financial Data
- Normalize extracted invoices and transactions.
- Maintain vendor, invoice, and transaction records.
- Use Decimal arithmetic for financial values.
- Preserve source document and extraction provenance.
- Support idempotent normalization.

### 3. Payment Reconciliation
- Match invoices with bank transactions.
- Prioritize explicit invoice references.
- Evaluate vendor identity, amount, date, and narration.
- Automatically allocate eligible unambiguous payments.
- Review ambiguous reconciliation candidates.
- Maintain allocation and review history.

### 4. Deterministic Anomaly Detection

LedgerLens uses rule-based financial checks to identify potential discrepancies, including:

- Duplicate invoices.
- Duplicate payments.
- Amount mismatches.
- Unmatched supplier-like payments.
- Over-allocation.
- Unusual payment amounts.
- Unexplained refunds and reversals.

Findings include severity, status, and supporting evidence.

**Important:** An anomaly is a review candidate, not proof of fraud.

### 5. AI-Powered Financial Investigations

The investigation workflow uses LangGraph and Gemini to analyze selected findings.

- Investigate existing anomaly findings.
- Retrieve linked financial records and reconciliation evidence.
- Use bounded, read-only investigation tools.
- Generate structured investigation summaries.
- Validate material claims against retrieved evidence.
- Persist investigation reports in JSON and Markdown.
- Maintain investigation lifecycle history.

AI does not independently allocate payments or modify canonical financial records.

### 6. Evidence & Auditability
- Source-linked financial evidence.
- PDF page references when verified.
- CSV source row references.
- Finding review history.
- Reconciliation and detection run records.
- Investigation lifecycle events.
- Persisted report versions.

## Architecture

LedgerLens follows a modular monolithic architecture.

```mermaid
flowchart TD
    A[Next.js Frontend] --> B[FastAPI Backend]
    B --> C[Document Processing]
    C --> D[PDF Extraction]
    C --> E[CSV Parsing]
    D --> F[Gemini Extraction]
    D --> G[Canonical Normalization]
    E --> G
    G --> H[PostgreSQL]
    H --> I[Payment Reconciliation]
    I --> J[Anomaly Detection]
    J --> K[Financial Findings]
    K --> L[LangGraph Investigation]
    L --> M[Gemini]
    L --> N[Evidence-backed Reports]
    N --> H
```

### Financial Processing Pipeline

```text
PDF Invoices + CSV Bank Statements
                |
                v
        Document Extraction
                |
                v
       Canonical Normalization
                |
                v
       Payment Reconciliation
                |
                v
       Anomaly Detection
                |
                v
       Financial Findings
                |
                v
       AI Investigation
                |
                v
      Evidence-backed Reports
```

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, TypeScript |
| Styling | Tailwind CSS, shadcn/ui |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| AI Provider | Google Gemini |
| AI Workflow | LangGraph |
| PDF Processing | PyMuPDF |
| Data Validation | Pydantic |
| Financial Calculations | Python Decimal |

## Engineering Principles

LedgerLens is designed around practical financial software engineering principles:

- **Deterministic first:** Financial calculations and allocation logic are not delegated to an LLM.
- **Evidence-backed AI:** Investigation claims must reference retrieved financial records or evidence.
- **Data provenance:** Canonical records retain their source document and extraction references.
- **Auditability:** Review decisions and workflow events are recorded.
- **Idempotency:** Repeated processing should not create duplicate canonical records or allocations.
- **Human oversight:** Ambiguous financial decisions require review.

## Evaluation

LedgerLens includes a reproducible synthetic financial dataset containing:

- 10 fictional vendors.
- 50 invoice PDFs.
- 200 bank statement transactions.
- Separate canonical evaluation data and ground-truth labels.

The conservative reconciliation baseline achieved:

- 100% allocation precision.
- 98% allocation recall.
- Zero false-positive allocations.

The anomaly evaluation achieved perfect precision and recall for its four labeled candidate scenarios in the synthetic evaluation dataset.

These results describe the generated evaluation dataset, not guaranteed real-world performance.

## Project Limitations

LedgerLens is currently a working prototype, not a production SaaS deployment.

Known limitations include:

- Multi-tenancy and organization-level data isolation are not implemented yet.
- Role-based access control (RBAC) is not implemented yet.
- OCR is not integrated for scanned PDFs.
- Investigation creation runs synchronously; background job processing is not implemented.
- PDF report export is not implemented.
- Some anomaly rules require sufficient historical data or specific evidence patterns.
- Human review remains necessary for uncertain financial matches and findings.
- The current reconciliation algorithm is designed around the synthetic evaluation dataset.

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js 20.9+
- PostgreSQL
- Gemini API key

### 1. Clone the repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd LedgerLens
```

### 2. Configure the environment

Copy the example environment file:

```bash
cp .env.example .env
```

Configure your PostgreSQL connection, Gemini API key, and Clerk authentication settings (see [docs/AUTHENTICATION.md](docs/AUTHENTICATION.md)).

Never commit API keys or production credentials.

### 3. Start PostgreSQL

Ensure your local PostgreSQL server is running and create the database configured in your backend environment.

### 4. Install backend dependencies

```bash
cd backend

python -m venv .venv
```

Activate the environment:

**Windows PowerShell**

```powershell
.venv\Scripts\Activate.ps1
```

**Linux / macOS**

```bash
source .venv/bin/activate
```

Install dependencies and apply migrations:

```bash
pip install -e ".[dev]"
alembic upgrade head
```

### 5. Start the backend

From the `backend/` directory:

```bash
uvicorn app.main:app --reload
```

Backend API:

`http://localhost:8000`

API documentation:

`http://localhost:8000/docs`

### 6. Start the frontend

Open another terminal:

```bash
cd frontend
npm install
```

Configure the frontend environment using the provided `.env.example` file:

```bash
cp .env.example .env.local
```

Set the backend API origin and Clerk frontend keys (see [docs/AUTHENTICATION.md](docs/AUTHENTICATION.md)):

```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_test_...
CLERK_SECRET_KEY=sk_test_...
NEXT_PUBLIC_CLERK_SIGN_IN_URL=/sign-in
NEXT_PUBLIC_CLERK_SIGN_UP_URL=/sign-up
NEXT_PUBLIC_CLERK_AFTER_SIGN_IN_URL=/dashboard
NEXT_PUBLIC_CLERK_AFTER_SIGN_UP_URL=/dashboard
```

Start the development server:

```bash
npm run dev
```

Frontend:

`http://localhost:3000`

## Synthetic Dataset

To generate the synthetic evaluation dataset:

```bash
cd backend

python -m scripts.generate_synthetic_data
```

The generator creates fictional invoice PDFs, a bank statement CSV, canonical evaluation data, and separate ground-truth labels.

## Running Tests

Backend:

```bash
cd backend
python -m pytest
```

Frontend:

```bash
cd frontend
npm test
```

Run the available TypeScript, lint, and production build checks using the scripts defined in `frontend/package.json`.

## Security & Data Handling

- API credentials must remain server-side.
- Financial amounts use decimal arithmetic.
- Uploaded documents are stored separately from the frontend.
- Evidence references preserve source provenance.
- Clerk JWT verification protects backend API routes and synchronizes authenticated users to PostgreSQL, while multi-tenancy and organization-level isolation are planned for the next phase.

Do not use real customer financial data in an unsecured deployment.

## Project Status

**Working prototype — Homingo Hackathon**

LedgerLens demonstrates an end-to-end financial investigation workflow combining Clerk authentication, deterministic financial processing, structured AI extraction, anomaly detection, and evidence-backed investigation reporting.

The next engineering milestones include multi-tenant architecture, organization roles and RBAC, background processing, and production-grade data security.

---

**LedgerLens — Making financial investigations more accessible, explainable, and evidence-driven.**