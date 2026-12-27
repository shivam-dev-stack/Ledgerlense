# LedgerLens — System Architecture

> **Status:** FastAPI/Next.js foundations, SQLAlchemy infrastructure, document/extraction and canonical financial migrations, upload/extraction/normalization endpoints, deterministic CSV parsing, Gemini-backed invoice structuring, deterministic reconciliation, evidence-backed anomaly detection, paginated evidence/audit APIs, a bounded LangGraph investigation API, and deterministic JSON/Markdown report generation are implemented. A user-facing investigation dashboard remains planned.

## 1. Architecture Overview

The MVP is planned as a modular monolith with supervised AI workflow orchestration.

The target system combines deterministic financial processing with LLM-assisted investigation.

### Architectural Principles

1. Financial calculations must be deterministic.
2. PostgreSQL is the source of truth.
3. AI agents orchestrate and investigate; they do not own financial calculations.
4. Every finding must have traceable evidence.
5. Business logic must remain independent of LLM providers.
6. Human review is required for significant financial conclusions.
7. Components must be independently testable.

### High-Level Architecture

```mermaid
flowchart TD
    U[Business Operator]

    subgraph Frontend
        UI[Next.js Application]
    end

    subgraph Backend
        API[FastAPI REST API]

        ING[Document Ingestion]
        EXT[Extraction Service]
        NORM[Normalization Service]

        FIN[Financial Engine]
        REC[Reconciliation Service]
        DET[Anomaly Detection]

        AG[LangGraph Orchestration]
        REP[Reporting Service]
    end

    subgraph AI
        GEM[Google Gemini]
    end

    subgraph Storage
        DB[(PostgreSQL)]
        FS[Document Storage]
    end

    U --> UI
    UI --> API

    API --> ING
    ING --> FS
    ING --> EXT
    EXT --> GEM
    EXT --> NORM

    NORM --> DB
    FIN --> DB
    REC --> FIN
    DET --> FIN

    API --> AG
    AG --> REC
    AG --> DET
    AG --> GEM
    AG --> REP

    REP --> DB
    API --> DB
```

---

## 2. Technology Stack

| Component | Technology |
|---|---|
| Frontend | Next.js |
| Language | TypeScript |
| UI | Tailwind CSS + shadcn/ui |
| Backend | FastAPI |
| Backend language | Python |
| Database | PostgreSQL |
| ORM | SQLAlchemy 2.x |
| Migrations | Alembic |
| LLM | Google Gemini |
| Agent orchestration | LangGraph |
| Validation | Pydantic v2 |
| PDF processing | PyMuPDF |
| OCR fallback | Optional Tesseract, if needed |
| CSV processing | Python CSV; Pandas only if justified |
| Testing | Pytest |
| Containerization | Docker Compose |

Redis and a background job worker can be introduced when asynchronous processing requires them. They are not mandatory for the initial implementation.

---

## 3. System Components

### 3.1 Frontend Layer

The frontend is responsible for user interaction.

Responsibilities:

- Document upload.
- Document processing status.
- Transaction overview.
- Reconciliation results.
- Investigation initiation.
- Investigation progress.
- Findings dashboard.
- Evidence visualization.
- Report presentation.

The frontend communicates with FastAPI through REST APIs.

The frontend must never perform authoritative financial calculations.

### 3.2 API Layer

The planned FastAPI layer provides the application's HTTP interface.

Responsibilities:

- Request validation.
- File upload handling.
- Investigation creation.
- Service invocation.
- Response serialization.
- Error handling.
- Processing status retrieval.

API endpoints must remain thin.

Business logic belongs in dedicated services.

### 3.3 Document Ingestion Service

The current service accepts:

- Supplier invoice PDFs.
- Bank statement CSV files.

Implemented steps:

1. Validate file extension and actual file format.
2. Enforce upload size limits.
3. Calculate SHA-256 document hash.
4. Store the original document.
5. Create a document metadata record and leave its status as `uploaded`.

The service stores files under generated local storage keys, rejects duplicate SHA-256 hashes, and exposes metadata without a filesystem path. PDF checking is a basic signature/structure check; CSV upload checks encoding and headers, while row-width and content issues are reported during extraction.

Document processing must remain idempotent. The upload API rejects an identical content hash with HTTP 409 rather than creating a second document record. Future import processing must also use stable row identity to prevent duplicate transaction rows. Do not rely on filenames or silently merge distinct imports.

### 3.4 Extraction Service

The implemented service stores append-only extraction versions and separates raw source material from Pydantic-validated output. CSV parsing uses Python's `csv` module and does not use Gemini. It detects common header variants or accepts explicit column mappings in the service, preserves source row numbers and raw cells, and reports malformed rows instead of silently dropping them.

For invoice PDFs, PyMuPDF extracts page text and references. When text is insufficient, the result is marked `needs_ocr`; Tesseract is not integrated. If Gemini credentials are missing or the provider is unavailable, extracted text is retained and the result is marked `awaiting_ai`. Configurable settings include model, request timeout, and prompt version. Provider responses are requested as schema-constrained JSON, parsed and validated with Pydantic, and raw response/model metadata are retained. Field citations are kept only when page and snippet match extracted page text.

For PDF invoices, extract:

- Supplier name.
- Supplier GSTIN, when available.
- Invoice number.
- Invoice date.
- Due date, when available.
- Currency.
- Subtotal.
- Tax amount.
- Total amount.
- Line items.

For bank statements, extract or parse:

- Transaction date.
- Description.
- Reference number.
- Debit amount.
- Credit amount.
- Balance, when available.

CSV parsing should be deterministic whenever the statement format is supported. Gemini should not be used unnecessarily for straightforward CSV parsing.

Validate structured extraction outputs with Pydantic before considering them for future canonical records. Preserve the raw extraction result and model metadata, including model identifier and extraction time, for audit and troubleshooting.

Invalid model output is recorded as failed; missing fields remain null with validation issues. Extraction output is not normalized and does not create canonical financial records.

### 3.5 Normalization Service

Converts extracted information into canonical financial records.

Responsibilities:

- Normalize vendor names.
- Normalize invoice numbers.
- Parse dates.
- Normalize currencies.
- Convert monetary values into Decimal.
- Normalize transaction direction.
- Detect missing required fields.
- Validate business constraints.

Original extracted values must remain available.

Normalization must not silently modify source evidence.

### 3.6 Financial Engine

The financial engine contains deterministic business logic.

It is independent of Gemini and LangGraph.

Responsibilities:

- Vendor matching.
- Invoice matching.
- Transaction matching.
- Amount comparison.
- Date-window comparison.
- Partial payment allocation.
- Split payment allocation.
- Duplicate candidate generation.
- Reversal and refund handling.

All monetary operations use Python `Decimal`; AI-generated calculations are not authoritative. Preserve currency and use PostgreSQL `NUMERIC` for canonical monetary values, with precision appropriate to the currency and explicit rounding rules where needed.

The financial engine must be testable independently.

### 3.7 Reconciliation Service

Coordinates invoice-to-bank transaction matching.

The implemented service prioritizes explicit invoice references. Vendor identity, exact amounts, date proximity, and description similarity support candidate ranking; description similarity alone never creates an allocation. Candidate scores are rankings, not probabilities.

Only unique, unambiguous debit references are automatically allocated. Other candidates remain pending for review. Refunds/credits, vendor conflicts, currency mismatches, duplicate invoice references, and underfunded multi-invoice payments are not automatically allocated.

Payment allocations are many-to-many. The service locks invoice and transaction rows, then checks aggregate allocated balances inside a database transaction. Excess and unmatched balances remain visible. Reconciliation runs are versioned, and candidate review actions are audited.

Represent debit/credit direction and refunds/reversals distinctly. Link a refund or reversal to its source transaction when known; do not treat it as an additional supplier payment or erase the original record.

Matching scores are candidate-ranking signals, not proof of fraud or calibrated probabilities.

### 3.8 Anomaly Detection Service

Identifies potential financial discrepancies using versioned deterministic rules for duplicate invoices, repeated equal-amount invoice-reference debits, referenced single-invoice payment excess, supplier-like unmatched debits, unusual allocated payment amounts with sufficient prior vendor history, persisted over-allocation, and narration-supported unexplained refunds/reversals. Partial and split payments are reconciliation outcomes, not anomaly types by themselves.

Findings reference existing canonical, allocation, candidate, run, document, and extraction records. Detection runs and repeated finding occurrences preserve rule versions and observed context. Stable deduplication retains previously reviewed findings and does not overwrite their evidence or status. Human status changes are audited; `confirmed` denotes a reviewer-confirmed discrepancy, not fraud. The audit feed projects existing finding, evidence, candidate-review, and run records instead of introducing a duplicate event table.

Evidence includes source hash and extraction version snapshots where available. Verified PDF citations retain their page and text snippet; CSV citations retain the canonical source row. Evidence rows are immutable through SQLAlchemy ORM operations, but this is not cryptographic or database-administrator-proof tamper protection.

All calculations use deterministic Python logic and `Decimal` for monetary comparisons. The unusual-amount rule uses prior same-currency payment history and reports insufficient history rather than inventing a baseline. No LLM is used to calculate or decide anomalies. Rule limitations and dataset evaluation are documented in the repository README and database design.

---

## 4. Supervised Investigation Workflow

Phase 10 implements one bounded LangGraph StateGraph, not a free-form multi-agent conversation or separate autonomous agents for each anomaly type. The Gemini planner selects from a request-scoped catalog and an allowlist of typed, read-only tools. Deterministic services and PostgreSQL remain authoritative.

The workflow does not run reconciliation or anomaly detection. It investigates findings that already exist. It cannot execute arbitrary SQL, access the filesystem or unrestricted network, alter canonical records or allocations, or approve/dismiss findings.

### 4.1 Planner and synthesis

Gemini is used only to create a structured investigation plan and synthesize investigation results from retrieved data. Both outputs are Pydantic-validated; invalid output is retried once with validation feedback, then fails in a controlled way. Planner IDs must belong to the supplied finding catalog, requested IDs must be preserved, and all tool calls must use the allowlist and configured bounds.

The structured investigation synthesis distinguishes verified observations, possible explanations, and unverified hypotheses. Each material claim must cite at least one canonical record ID returned by a read-only tool or a retrieved finding; an ID merely linked by a finding or listed as not found is not accepted. Evidence citations must also belong to the retrieved evidence set. The synthesis compares amounts only in relevant currency/direction/allocation context, examines available dates, and treats equal or similar amounts as insufficient proof of duplicate payments. Gemini does not perform monetary arithmetic: quantified exposure is included only when a deterministic value is already present in retrieved data. Missing or conflicting records must be stated, and unsupported cases explicitly conclude that no financial conclusion can be established. The validator rejects unavailable/unretrieved citations, changed finding statuses, and prohibited fraud assertions. Model confidence is not treated as a calibrated probability.

### 4.2 Allowlisted tools

Tools retrieve finding details and evidence, linked invoices and bank transactions, payment allocations, reconciliation runs/candidates, vendor invoice/payment context, and related-transaction comparisons. Inputs are derived from retrieved finding/evidence references and validated before querying. Queries use deterministic ordering and bounded result sets; missing IDs are reported as missing, never as returned records. Tool results contain compact structured data and canonical record IDs rather than ORM objects or document contents.

### 4.3 Persistence and audit

Each execution is persisted as an `investigations` record with a normalized `investigation_findings` association, lifecycle status/timestamps, question, model and workflow versions, structured synthesis, execution metadata, and safe error summary. The existing audit feed projects investigation-created and investigation-completed/failed events from these rows; no duplicate event table was introduced.

### 4.4 Deterministic report generation

Phase 11 keeps report assembly outside LangGraph. A dedicated service accepts only completed investigations, validates the persisted structured synthesis, reads current linked findings and evidence through the existing evidence service, and builds a Pydantic-validated report. It does not call Gemini or alter findings, allocations, or canonical financial records.

The first `GET /api/v1/investigations/{id}/report` request persists an immutable report version containing JSON and Markdown; subsequent requests return that version. The report includes record and evidence IDs, stored PDF page/CSV row references only when available, and amount comparisons only when source values exist. Missing or unsupported evidence is stated as a limitation. Markdown is produced from the same validated JSON structure. PDF export is not implemented.

---

## 5. Investigation Execution

```mermaid
flowchart TD
    A[POST investigation request]
    B[Validate question and finding IDs]
    C[Build bounded finding catalog]
    D[Gemini structured planning]
    E[Retrieve findings and evidence]
    F[Execute allowlisted read-only tools]
    G[Gemini structured synthesis]
    H[Validate report and citations]
    I[Persist completed or failed result]
    A --> B --> C --> D --> E --> F --> G --> H --> I
```

### Workflow Constraints

- The API executes the graph synchronously; no queue, worker, or checkpoint store is used.
- The graph has a configured recursion limit, finding/evidence/tool-call bounds, and controlled terminal failure routing. Synthesis is blocked unless each selected finding has at least one retrieved financial record; persisted execution metadata records per-call result counts and per-finding financial-record counts.
- Structured planning and synthesis outputs are validated, including record/evidence references.
- Successful, failed, and provider-error outcomes are persisted; lifecycle events are available through the audit feed.
- Reports do not change finding status or canonical financial records.
- First report retrieval validates completed status, persists an immutable report version, and adds a projected `investigation.report_generated` audit event.

### Report generation request

```mermaid
flowchart LR
    A[GET report JSON or Markdown]
    B[Require completed investigation]
    C[Load persisted synthesis, findings, and evidence]
    D[Build and validate report object]
    E[Persist immutable version]
    F[Return requested format]
    A --> B --> C --> D --> E --> F
```

---

## 6. LangGraph State Design

The graph state should contain structured identifiers and intermediate results.

Implemented state contains compact IDs, dictionaries, and bounded outputs:

```python
class InvestigationState(TypedDict, total=False):
    investigation_id: str
    user_question: str
    requested_finding_ids: list[str]
    available_finding_ids: list[str]
    selected_finding_ids: list[str]
    retrieved_findings: list[dict]
    retrieved_evidence: list[dict]
    tool_results: list[dict]
    investigation_plan: dict
    final_report: dict | None
    errors: list[dict]
    execution_metadata: dict
    status: str
```

Do not put entire PDF files, large document contents, or unnecessary database objects into graph state.

Use database IDs and retrieve source records through controlled tools.

PostgreSQL remains authoritative. The current workflow does not enable LangGraph checkpointing; durable execution state is represented by the persisted investigation record and its final outcome.

---

## 7. Data Architecture

PostgreSQL is intended to store canonical financial data and investigation history.

### Core Entities

| Entity | Responsibility |
|---|---|
| documents | Uploaded source documents |
| bank_imports | Bank statement import metadata |
| document_extractions | Raw and normalized extraction results |
| vendors | Supplier information |
| invoices | Invoice header information |
| invoice_items | Invoice line items |
| bank_transactions | Bank transaction records |
| payment_allocations | Invoice-to-payment relationships |
| investigations | Investigation requests and status |
| findings | Potential financial irregularities |
| evidence | Supporting source references |
| investigation_events | Investigation audit history |

### Relationship Overview

```mermaid
erDiagram
    DOCUMENTS ||--o{ INVOICES : contains
    DOCUMENTS ||--o{ BANK_IMPORTS : contains
    DOCUMENTS ||--o{ DOCUMENT_EXTRACTIONS : produces

    VENDORS ||--o{ INVOICES : issues
    VENDORS ||--o{ BANK_TRANSACTIONS : associated_with

    INVOICES ||--o{ INVOICE_ITEMS : contains
    INVOICES ||--o{ PAYMENT_ALLOCATIONS : receives

    BANK_IMPORTS ||--o{ BANK_TRANSACTIONS : imports
    BANK_TRANSACTIONS ||--o{ PAYMENT_ALLOCATIONS : allocated_to

    INVESTIGATIONS ||--o{ FINDINGS : produces
    FINDINGS ||--o{ EVIDENCE : supported_by
    DOCUMENTS ||--o{ EVIDENCE : referenced_by
    INVESTIGATIONS ||--o{ INVESTIGATION_EVENTS : records
```

### Data Integrity

- Use `NUMERIC` for canonical monetary database columns and retain currency.
- Preserve source document references.
- Use foreign-key constraints.
- Use unique constraints where appropriate.
- Preserve raw extraction output.
- Preserve extraction/model metadata and corrections without overwriting original extraction history.
- Maintain investigation event history.
- Record matching method and status.
- Make imports idempotent using content hashes and stable import-row identities; retries must not create duplicate canonical records.
- Apply related invoice, transaction, and payment-allocation writes in database transactions.
- Keep transaction direction, refunds, and reversals distinguishable in canonical records.

---

## 8. Evidence Architecture

Evidence is a first-class part of the system.

A potential finding should reference existing records and source locations:

- Finding ID.
- Investigation ID.
- Source document ID.
- Invoice ID, when applicable.
- Bank transaction ID, when applicable.
- Page number or CSV row number.
- Field name.
- Extracted value.
- Supporting explanation.

Example:

A potential duplicate payment finding may reference:

- Supplier: ABC Industrial Supplies.
- Invoice: INV-2026-001.
- Invoice amount: INR 25,000.
- First bank transaction: TXN-001.
- Second bank transaction: TXN-045.
- Both transactions are debit transactions.
- Both payments appear associated with the same invoice.

The system must investigate reversals, refunds, and legitimate repeated payments before presenting a duplicate payment candidate as a strong finding.

Evidence must be retrievable and independently verifiable. Never invent document, invoice, transaction, page, or row references. Findings remain candidates until human review; reports must state uncertainty and must not describe a candidate as confirmed fraud.

---

## 9. Target API Contract

All backend APIs use the `/api/v1` prefix.

### Documents

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /documents/upload | Upload a document |
| GET | /documents | List documents |
| GET | /documents/{id} | Get document details |
| GET | /documents/{id}/status | Get processing status |

### Bank Imports

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /bank-imports | Create bank import |
| GET | /bank-imports/{id} | Get import details |

### Transactions

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /transactions | List bank transactions |

### Reconciliation

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/v1/reconciliation/run | Start deterministic reconciliation |
| GET | /api/v1/reconciliation/runs | List reconciliation runs |
| GET | /api/v1/reconciliation/runs/{run_id} | Get run status and summary |
| GET | /api/v1/reconciliation/candidates | List ranked candidates |
| POST | /api/v1/reconciliation/allocations | Create a validated manual allocation |
| POST | /api/v1/reconciliation/candidates/{candidate_id}/review | Approve, reject, or leave unmatched |
| GET | /api/v1/reconciliation/transactions/{transaction_id}/status | Get transaction allocation status |
| GET | /api/v1/invoices/{invoice_id}/payments | Get calculated invoice payment status |

### Investigations

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /investigations | Create investigation |
| GET | /investigations/{id} | Get investigation details |
| POST | /investigations/{id}/messages | Submit follow-up request |

### Findings

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/v1/anomalies/detect | Run deterministic anomaly rules |
| GET | /api/v1/anomalies | Paginated findings with type/severity/status/vendor filters |
| GET | /api/v1/anomalies/{finding_id} | Get finding evidence and review history |
| GET | /api/v1/anomalies/{finding_id}/evidence | List paginated, source-linked evidence |
| PATCH | /api/v1/anomalies/{finding_id}/status | Record an audited finding status change |
| GET | /api/v1/anomalies/runs | List versioned detection runs |

### Audit

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /api/v1/audit/events | List paginated audit events with event type/entity filters |

### Dashboard

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /dashboard/summary | Get financial investigation summary |

Long-running processing should return a job or investigation ID and expose status through a separate endpoint.

---

## 10. Document Storage

Original documents must be stored separately from relational database records.

Initial implementation:

- Local filesystem storage.
- Database stores document metadata and storage path.
- SHA-256 hashes identify identical files.

Future implementation may introduce S3-compatible object storage.

Do not store large PDF binaries directly in PostgreSQL for the MVP.

---

## 11. Error Handling and Reliability

Every major processing stage must have explicit status tracking.

Suggested statuses:

- PENDING
- PROCESSING
- COMPLETED
- FAILED
- NEEDS_REVIEW

Handle:

- Invalid documents.
- Unsupported file formats.
- OCR failures.
- Gemini API errors.
- Invalid structured outputs.
- Database failures.
- Reconciliation errors.
- Agent workflow failures.
- Report generation failures.

Retries must not create duplicate financial records or duplicate payment allocations.

Persist intermediate processing results where useful for recovery.

---

## 12. Security Architecture

The initial deployment uses one seeded demo company and synthetic financial data.

Security requirements:

- Keep API keys in backend environment variables.
- Validate uploaded files.
- Enforce upload size limits.
- Prevent path traversal.
- Never execute uploaded content.
- Never execute arbitrary SQL generated by an LLM.
- Avoid exposing raw financial documents publicly.
- Avoid logging unnecessary sensitive financial details.

Authentication and multi-tenant isolation are future requirements before accepting real customer financial data in a public deployment.

---

## 13. Testing and Evaluation Architecture

Evaluate the system using synthetic financial datasets with known ground truth.

### Component Tests

- Document validation.
- PDF extraction schema validation.
- CSV parsing.
- Data normalization.
- Monetary calculations.
- Vendor matching.
- Reconciliation.
- Anomaly detection.
- Evidence generation.

### Integration Tests

- PDF upload to extraction.
- CSV upload to transaction storage.
- Invoice-to-payment reconciliation.
- Investigation workflow.
- Evidence-backed report generation.

### Evaluation Metrics

- Extraction field accuracy.
- Reconciliation precision and recall.
- Duplicate payment detection precision and recall.
- False-positive rate.
- Evidence traceability.
- Investigation completion rate.

Do not optimize only for the number of anomalies detected. False positives matter, especially in financial investigations.

---

## 14. Deployment Architecture

Initial deployment uses Docker Compose.

Expected services:

- Frontend.
- Backend.
- PostgreSQL.

Gemini is accessed through its external API.

A background worker and Redis may be added if processing requirements justify them.

Development and deployment environments must use environment-based configuration.

---

## 15. Implementation Priorities

Build in the following order:

1. Repository and application foundation.
2. PostgreSQL configuration and migrations.
3. Document ingestion.
4. PDF and CSV parsing.
5. Gemini structured extraction.
6. Data normalization.
7. Financial reconciliation engine.
8. Anomaly detection.
9. Evidence generation.
10. LangGraph orchestration.
11. Investigation reporting.
12. Frontend integration.
13. Testing and evaluation.
14. Deployment and demo preparation.

Do not begin with autonomous agents.

The financial data pipeline and deterministic engine must work first.

---

## 16. Architecture Decision Summary

| Decision | Choice | Reason |
|---|---|---|
| Application architecture | Modular monolith | Faster development and simpler deployment |
| Backend | FastAPI | Python ecosystem and async API support |
| Frontend | Next.js | Modern interactive application |
| Database | PostgreSQL | Relational financial data integrity |
| ORM | SQLAlchemy | Explicit database modeling |
| LLM | Gemini | Structured extraction and investigation |
| Orchestration | LangGraph | Bounded, synchronous investigation graph |
| Financial logic | Deterministic Python | Reproducibility and correctness |
| Document storage | Local filesystem initially | Simplicity for MVP |
| Background processing | Optional worker | Avoid unnecessary infrastructure |
| Vector database | Not required initially | Financial reconciliation is primarily relational |

---

## Final Architecture Principle

LedgerLens must never confuse an AI-generated explanation with verified financial evidence.

The system should be capable of explaining exactly:

- What was detected.
- Which records were compared.
- Why a discrepancy was identified.
- Which source documents support the finding.
- What remains uncertain.
- What requires human review.

**Reliability, traceability, and financial correctness take priority over agent complexity.**