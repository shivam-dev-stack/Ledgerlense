# LedgerLens — Technology Stack

> **Status:** This is the selected target stack. Minimal backend/frontend scaffolds, SQLAlchemy/Alembic infrastructure, document and extraction tables, PDF/CSV ingestion, deterministic CSV parsing, PyMuPDF text extraction, and Gemini invoice structuring are implemented; normalization and financial workflows are not.

## 1. Overview

The target MVP uses a Python backend, a TypeScript frontend, PostgreSQL for financial data, and Google's Gemini models for structured extraction and investigation assistance.

The target system follows a modular monolithic architecture with supervised workflow orchestration.

### Technology Selection Principles

- Production-grade and maintainable technologies.
- Strong Python ecosystem for AI and financial processing.
- Deterministic financial calculations.
- Structured LLM outputs.
- Minimal infrastructure complexity.
- Clear separation of responsibilities.
- Fast development without compromising correctness.

---

## 2. Technology Summary

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend Framework | Next.js | Web application |
| Frontend Language | TypeScript | Type safety |
| Styling | Tailwind CSS | UI styling |
| UI Components | shadcn/ui | Reusable components |
| Backend Framework | FastAPI | REST API |
| Backend Language | Python 3.12+ | Business logic and AI |
| Database | PostgreSQL | Persistent financial data |
| ORM | SQLAlchemy 2.x | Database operations |
| Migrations | Alembic | Database schema management |
| Multipart uploads | python-multipart | FastAPI form-file request parsing |
| Initial file storage | Local filesystem | Store original uploaded documents outside the frontend |
| Validation | Pydantic v2 | Input and output validation |
| LLM Provider | Google Gemini | Structured extraction and investigation |
| AI SDK | Google Gen AI SDK | Gemini integration |
| Agent Framework | LangGraph | Workflow orchestration |
| PDF Processing | PyMuPDF | PDF text extraction |
| Synthetic PDF Generation | ReportLab (development dependency) | Reproducible invoice fixtures |
| OCR | Tesseract (optional fallback) | Scanned document fallback, if needed |
| Data Processing | Python standard library; Pandas only if justified | Tabular data processing |
| Testing | Pytest | Backend testing |
| HTTP Testing | HTTPX | API integration testing |
| Containerization | Docker | Application packaging |
| Orchestration | Docker Compose | Local service orchestration |
| Version Control | Git | Source control |

---

## 3. Frontend Stack

### 3.1 Next.js

**Technology:** Next.js with App Router

Responsibilities:

- Application routing.
- Dashboard rendering.
- Document upload interface.
- Investigation interface.
- Findings visualization.
- Evidence presentation.
- Backend API communication.

Use Server Components by default.

Use Client Components only when interactivity or browser APIs are required.

### 3.2 TypeScript

Responsibilities:

- Type-safe application development.
- API response typing.
- Component props.
- Form data validation.
- Shared frontend interfaces.

Avoid unnecessary `any` types.

Use explicit interfaces for API contracts.

### 3.3 Tailwind CSS

Responsibilities:

- Responsive layouts.
- Dashboard styling.
- Consistent spacing and typography.
- Reusable design patterns.

### 3.4 shadcn/ui

Responsibilities:

- Buttons.
- Forms.
- Dialogs.
- Tables.
- Cards.
- Dropdowns.
- Notifications.
- Dashboard components.

Use shadcn/ui components as a foundation, not as a restriction on product design.

### Frontend Architecture

```text
frontend/
└── src/
    ├── app/
    ├── components/
    ├── features/
    │   ├── documents/
    │   ├── transactions/
    │   ├── reconciliation/
    │   ├── investigations/
    │   └── findings/
    ├── hooks/
    ├── lib/
    └── types/
```

Keep feature-specific UI and logic inside their respective feature modules.

---

## 4. Backend Stack

### 4.1 Python

**Minimum version:** Python 3.12

Python is the primary backend language because of its financial data processing and AI ecosystem.

Responsibilities:

- Financial calculations.
- Document processing.
- Data normalization.
- Reconciliation.
- Anomaly detection.
- AI integration.
- Agent orchestration.
- Reporting.

Use type hints throughout the backend.

### 4.2 FastAPI

Responsibilities:

- REST API development.
- Request validation.
- Response serialization.
- Dependency injection.
- API documentation.
- Async request handling.

Use versioned endpoints:

`/api/v1/`

Keep HTTP handlers thin.

Business logic must live in service modules.

### 4.3 Pydantic v2

Responsibilities:

- API request schemas.
- API response schemas.
- Financial extraction schemas.
- Agent input validation.
- Agent output validation.
- Configuration validation.

Never trust unvalidated LLM responses.

### 4.4 SQLAlchemy 2.x

Responsibilities:

- ORM models.
- Database sessions.
- Relationships.
- Query execution.
- Transaction management.

Use SQLAlchemy's typed ORM patterns with `Mapped` and `mapped_column`.

### 4.5 Alembic

Responsibilities:

- Database schema migrations.
- Migration history.
- Schema version management.

Every database schema modification must be represented through an Alembic migration.

---

## 5. Database Stack

### PostgreSQL

PostgreSQL is the primary relational database and the source of truth for LedgerLens.

It stores:

- Documents metadata.
- Bank imports.
- Extraction records.
- Vendors.
- Invoices.
- Invoice items.
- Bank transactions.
- Payment allocations.
- Investigations.
- Findings.
- Evidence.
- Investigation events.

### Database Design Rules

- Use UUID primary keys.
- Use foreign-key constraints.
- Use PostgreSQL `NUMERIC` for canonical monetary values and retain currency. Select precision appropriate to supported currencies; do not assume every currency has two decimal places.
- Use JSONB for flexible metadata.
- Use TIMESTAMPTZ for timestamps.
- Use indexes for frequently queried fields.
- Use database transactions for related financial updates.

### Financial Precision

Python:

```python
from decimal import Decimal

amount = Decimal("12500.50")
```

PostgreSQL:

```sql
NUMERIC(18, 2)
```

Never use floating-point arithmetic for financial calculations.

### Redis

Redis is optional for the initial MVP.

Potential future responsibilities:

- Background job queues.
- Job status coordination.
- Caching.
- Rate limiting.

Do not introduce Redis unless asynchronous workload requirements justify it.

---

## 6. AI and LLM Stack

### 6.1 Google Gemini

**Provider:** Google

Planned responsibilities:

- Structured invoice extraction.
- Document interpretation.
- Investigation reasoning.
- Financial discrepancy explanations.
- Report drafting.

Use the official Google Gen AI SDK.

Keep all Gemini interactions inside dedicated backend integration modules.

### Configuration

```env
GEMINI_API_KEY=
GEMINI_MODEL=
```

The model identifier must be configurable.

Do not hardcode a model name across the application.

### LLM Reliability Rules

- Validate structured outputs.
- Handle rate limits.
- Handle timeouts.
- Handle malformed responses.
- Preserve raw model responses.
- Track model and prompt versions.
- Avoid unnecessary repeated model calls.
- Never treat model-generated financial calculations as authoritative.

### 6.2 LangGraph

Planned responsibilities:

- Supervisor orchestration.
- Conditional workflow routing.
- Investigation state management.
- Specialist agent coordination.
- Workflow retries and recovery.

LangGraph is an orchestration layer, not a replacement for business services.

Agents must call deterministic backend tools for financial calculations.

### Agent Design

Initial agents:

1. Supervisor Agent.
2. Document Agent.
3. Reconciliation Agent.
4. Investigation Agent.
5. Reporting Agent.

Each agent must have a clearly defined responsibility.

Avoid unrestricted tool access.

---

## 7. Document Processing Stack

### 7.1 PyMuPDF

Responsibilities:

- PDF text extraction.
- Page-level extraction.
- Document metadata inspection.
- Source page references.

### 7.2 Tesseract OCR

Responsibilities:

- OCR fallback for scanned documents.
- Text extraction from image-based PDFs.

OCR must be invoked only when normal text extraction is insufficient.

### 7.3 Python CSV Module

Use Python's built-in CSV module for straightforward bank statement parsing.

Responsibilities:

- CSV reading.
- Header normalization.
- Row parsing.
- Basic format validation.

### 7.4 Pandas

Use Pandas for:

- Tabular transformations.
- Dataset generation and analysis.
- Batch financial data inspection.
- Evaluation metrics.

Avoid using Pandas where a simple Python operation is sufficient.

---

## 8. Testing Stack

### Pytest

Primary backend testing framework.

Test:

- Financial calculations.
- Normalization.
- Reconciliation.
- Payment allocations.
- Anomaly detection.
- Evidence generation.
- Agent workflows.

### HTTPX

Used for FastAPI integration testing.

### Testing Principles

- Test deterministic financial logic independently.
- Use synthetic financial datasets.
- Maintain known expected outcomes.
- Include edge cases.
- Test failure scenarios.
- Evaluate false positives and false negatives.

Do not rely exclusively on LLM-based evaluations.

---

## 9. Infrastructure and Deployment

### Docker

Used to package application components.

### Docker Compose

Used for local development and initial deployment.

Initial services:

- Frontend.
- Backend.
- PostgreSQL.

Gemini is accessed through Google's external API.

### File Storage

Initial implementation:

- Local filesystem.

Future option:

- S3-compatible object storage.

Keep file storage operations behind a dedicated service boundary.

### Deployment Principles

- Environment-based configuration.
- No secrets inside source code.
- Health checks.
- Database migrations.
- Persistent database storage.
- Persistent document storage.
- Structured application logging.

---

## 10. Development Dependencies

### Backend

Primary dependency categories:

- FastAPI and Uvicorn.
- SQLAlchemy and Alembic.
- Psycopg.
- Pydantic and pydantic-settings.
- Google Gen AI SDK.
- LangGraph.
- PyMuPDF.
- Pandas.
- Pytest and HTTPX.

Optional dependencies:

- OCR libraries.
- Redis client.
- Background job framework.

Pin compatible dependency versions and maintain a reproducible lockfile.

### Frontend

Primary dependency categories:

- Next.js.
- React.
- TypeScript.
- Tailwind CSS.
- shadcn/ui dependencies.
- Form and schema validation libraries when needed.

Avoid unnecessary frontend libraries.

---

## 11. Technology Decisions and Alternatives

| Concern | Selected | Alternative Considered | Reason |
|---|---|---|---|
| Backend | FastAPI | Django REST Framework | Python-first API and AI integration |
| Frontend | Next.js | Vite + React | Integrated application framework |
| Database | PostgreSQL | MongoDB | Relational financial integrity |
| ORM | SQLAlchemy | Django ORM | Explicit database modeling |
| LLM | Gemini | Other hosted LLMs | Selected provider for MVP |
| Orchestration | LangGraph | Custom state machine | Structured multi-step workflows |
| PDF | PyMuPDF | pdfplumber | PDF text extraction |
| OCR | Tesseract | PaddleOCR | Initial fallback option |
| Containerization | Docker | Bare-metal deployment | Reproducibility |

These are project decisions, not claims that alternatives are inherently inferior.

---

## 12. Technologies Explicitly Excluded from Initial MVP

Do not introduce the following without a concrete requirement:

- Microservices.
- Kubernetes.
- Kafka.
- Vector databases.
- Complex distributed systems.
- Multiple LLM providers.
- Unrestricted autonomous agents.
- Complex caching infrastructure.
- Unnecessary workflow engines.

Financial reconciliation is primarily relational and deterministic.

A vector database is not required for the initial invoice-payment matching workflow.

---

## 13. Version Management Policy

Use compatible, stable dependency versions.

Rules:

1. Use Python 3.12 or newer within the selected environment.
2. Use a supported Node.js LTS release.
3. Pin backend dependency versions.
4. Maintain a frontend lockfile.
5. Avoid automatic major dependency upgrades during the hackathon.
6. Document significant dependency changes.
7. Test compatibility before upgrading core libraries.

Do not invent or assume exact package versions without verifying compatibility at installation time.

---

## 14. Final Technology Philosophy

LedgerLens should use technology to solve financial investigation problems, not to demonstrate technology complexity.

The system prioritizes:

- Python for financial and AI processing.
- PostgreSQL for structured financial data.
- Gemini for language understanding and document interpretation.
- LangGraph for controlled investigation workflows.
- Next.js for the user experience.
- Docker for reproducible deployment.

**Choose the simplest technology that satisfies the requirement reliably.**

Do not add infrastructure merely because it is popular in AI engineering.