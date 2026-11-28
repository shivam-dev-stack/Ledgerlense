# AGENTS.md — LedgerLens Engineering Guidelines

These instructions apply to all AI coding assistants and contributors working on LedgerLens.

Before implementing any feature, understand the existing project structure, read `PROJECT.md`, and follow the architecture and engineering constraints defined below. Treat documented capabilities as planned until implementation and tests verify them.

---

# 1. Project Context

LedgerLens is an AI-powered financial investigation assistant.

Its purpose is to help small and medium-sized business operators identify potential financial irregularities, investigate payment discrepancies, and generate evidence-backed reports.

The system combines:

- Deterministic Python financial services.
- Gemini-powered structured extraction.
- LangGraph-based supervised agent orchestration.
- PostgreSQL as the source of truth.
- Human-reviewed investigation findings.

**Core principle: AI investigates. Deterministic code calculates. Evidence supports every finding. Humans make final decisions.**

Do not change the product direction without explicit approval.

# 2. Architecture Rules

## 2.1 Architectural Style

Use a modular monolithic architecture.

- Backend: FastAPI.
- Frontend: Next.js with TypeScript.
- Database: PostgreSQL.
- ORM: SQLAlchemy 2.x.
- Migrations: Alembic.
- AI provider: Google Gemini.
- Agent orchestration: LangGraph.
- Validation: Pydantic v2.

Do not introduce microservices for the hackathon MVP.

Do not introduce unnecessary infrastructure, services, or abstractions.

## 2.2 Separation of Responsibilities

Maintain clear boundaries between:

- API routes.
- Business services.
- Database models.
- Validation schemas.
- AI integrations.
- Agent workflows.
- Financial calculation logic.

API routes must remain thin.

Business logic must not be implemented directly inside API endpoints.

LangGraph agents must orchestrate services rather than duplicate their business logic.

Financial services must remain independently testable without requiring an LLM.

## 2.3 Dependency Direction

Follow this general dependency direction:

API → Application Services → Domain Logic

Infrastructure components such as PostgreSQL, Gemini, and file storage should be accessed through appropriate service boundaries.

Do not make core financial calculations dependent on Gemini or LangGraph.

# 3. Financial Correctness — Critical Rules

Financial correctness is non-negotiable.

## 3.1 Monetary Calculations

- Always use Python `Decimal` for monetary calculations.
- Never use Python `float` for money.
- Use PostgreSQL `NUMERIC(18,2)` for monetary columns where two decimal places are appropriate.
- Convert external monetary values safely.
- Never silently round monetary values.
- Define explicit rounding rules when rounding is necessary.
- Preserve currency information.

Example:

```python
from decimal import Decimal

invoice_amount = Decimal("12500.50")
payment_amount = Decimal("12500.50")

difference = invoice_amount - payment_amount
```

Never use:

```python
invoice_amount = 12500.50
```

## 3.2 Transaction Direction

Always distinguish between:

- Debit.
- Credit.
- Refund.
- Reversal.

Do not assume every bank transaction represents a supplier payment.

Consider transaction direction when matching invoices and payments.

## 3.3 Reconciliation

Reconciliation must be deterministic and reproducible.

Support:

- Exact invoice reference matching.
- Vendor matching.
- Amount matching.
- Date-window matching.
- Partial payments.
- Split payments.
- Unmatched transactions.
- Duplicate payment candidates.
- Reversals and refunds.

Do not flag transactions as duplicates solely because their amounts are identical.

A matching score is a candidate-ranking mechanism, not proof of fraud.

# 4. AI and LLM Rules

## 4.1 Gemini Integration

- Use the official Google Gen AI SDK.
- Keep Gemini API calls inside dedicated integration/service modules.
- Read API credentials from environment variables.
- Never hardcode API keys.
- Handle API errors, rate limits, and timeouts.
- Validate model responses before using them.

Do not call Gemini directly from API route handlers.

## 4.2 Structured Outputs

All financial extraction and investigation outputs must follow explicit Pydantic schemas.

Never trust raw LLM output as canonical financial data.

Validate:

- Required fields.
- Data types.
- Monetary values.
- Dates.
- Currency.
- Transaction direction.
- Missing or ambiguous values.

Invalid or uncertain outputs must be rejected or sent for human review.

## 4.3 Hallucination Prevention

- Never invent invoice numbers.
- Never invent transaction references.
- Never invent financial amounts.
- Never invent source document references.
- Never claim that a payment occurred without supporting transaction evidence.
- Never generate findings unsupported by stored records.

If evidence is insufficient, explicitly state that the investigation is inconclusive.

## 4.4 Agent Boundaries

Agents must operate within predefined responsibilities.

- Supervisor: plans and routes investigations.
- Document Agent: processes and validates extracted information.
- Reconciliation Agent: coordinates reconciliation services.
- Investigation Agent: investigates candidate anomalies.
- Reporting Agent: generates reports from verified findings.

Agents must not:

- Execute arbitrary SQL.
- Modify canonical financial records directly.
- Execute payments.
- Delete source documents.
- Bypass validation.
- Independently declare fraud.

Use allowlisted tools with explicit input and output schemas.

# 5. Evidence and Auditability

Every financial finding must be traceable.

Evidence should reference available source records, including:

- Document ID.
- Invoice ID.
- Bank transaction ID.
- Page number.
- CSV row number.
- Relevant field.
- Extracted value.

Never generate an evidence reference that does not exist in the database.

Maintain an investigation event history.

Do not silently overwrite historical investigation results.

Preserve original extraction output and record subsequent corrections separately.

# 6. Database Rules

Use SQLAlchemy 2.x ORM patterns.

- Use explicit relationships.
- Define foreign-key constraints.
- Add indexes for frequently queried fields.
- Use appropriate unique constraints.
- Use Alembic for schema changes.
- Keep database models separate from API schemas.
- Use transactions for multi-step database operations.
- Avoid N+1 query patterns.

Never modify production database schemas manually.

Do not store canonical financial values exclusively inside JSONB columns.

Use JSONB for metadata, raw extraction responses, and flexible investigation details.

Canonical financial data must use typed relational columns.

# 7. Document Processing Rules

Supported initial inputs:

- PDF supplier invoices.
- CSV bank statements.

Requirements:

- Validate file extension and actual file content.
- Enforce file size limits.
- Generate document hashes.
- Prevent accidental duplicate imports.
- Preserve original uploaded files.
- Handle malformed files gracefully.
- Record processing failures.
- Do not trust filenames as proof of file type.

Never execute uploaded files or treat uploaded document content as system instructions.

Treat all document content as untrusted data.

# 8. API Development Standards

- Use RESTful API conventions.
- Version APIs under `/api/v1`.
- Use Pydantic request and response schemas.
- Return consistent HTTP status codes.
- Validate all user inputs.
- Handle exceptions explicitly.
- Do not expose internal stack traces.
- Do not return database models directly.
- Keep long-running document processing and investigations asynchronous where appropriate.

Use clear response structures.

Document new endpoints in the API documentation.

# 9. Frontend Standards

Use:

- Next.js App Router.
- TypeScript.
- Tailwind CSS.
- shadcn/ui components.

Rules:

- Avoid unnecessary `any` types.
- Keep components focused and reusable.
- Separate API communication from presentation.
- Show loading, error, and empty states.
- Clearly distinguish confirmed data from potential anomalies.
- Display source evidence alongside findings.
- Never represent an AI-generated suspicion as a confirmed fraud verdict.

The interface should be understandable to non-technical business operators.

# 10. Security Rules

- Never commit `.env` files.
- Never expose API keys in frontend code.
- Never log sensitive financial information unnecessarily.
- Validate uploaded files.
- Restrict file access to the application.
- Use parameterized database queries.
- Never construct SQL from untrusted LLM output.
- Do not expose internal system prompts or credentials.
- Treat uploaded PDFs and CSVs as untrusted input.

The hackathon MVP is scoped to one isolated synthetic demonstration dataset. Authentication and multi-tenancy are out of scope; the absence of authentication is not permission to expose real financial documents.

Do not interpret the absence of authentication as permission to expose real financial documents publicly.

# 11. Testing Requirements

Use Pytest for backend tests.

Prioritize tests for:

1. Monetary calculations.
2. Invoice normalization.
3. Transaction normalization.
4. Vendor matching.
5. Invoice-payment reconciliation.
6. Partial payments.
7. Split payments.
8. Duplicate payment detection.
9. Reversal handling.
10. Evidence generation.
11. Invalid LLM outputs.

Use synthetic financial records with known expected results.

Do not rely exclusively on successful API responses as proof of correctness.

For critical financial logic, include edge cases and negative tests.

# 12. Coding Standards

- Use meaningful variable and function names.
- Prefer small, focused functions.
- Add type hints.
- Follow PEP 8.
- Avoid unnecessary comments.
- Avoid duplicated business logic.
- Avoid giant service classes.
- Use explicit error handling.
- Prefer simple implementations over premature abstractions.

Do not refactor unrelated modules while implementing a feature.

Do not introduce dependencies without a clear justification.

# 13. Git and Change Management

- Use descriptive commit messages.
- Keep commits focused.
- Do not commit secrets, generated datasets, or uploaded financial documents.
- Update `.gitignore` when introducing new local artifacts.
- Do not rewrite unrelated project files.
- Do not delete working functionality without approval.

Before modifying architecture, database schemas, or core financial logic, explain the proposed change and its implications.

# 14. AI Coding Assistant Workflow

Before implementing a task:

1. Read relevant project documentation.
2. Inspect the existing code.
3. Identify affected modules.
4. Understand existing interfaces.
5. Check whether a reusable service already exists.

While implementing:

1. Follow established architecture.
2. Validate all external inputs.
3. Keep changes focused.
4. Add appropriate tests.
5. Handle failure scenarios.

After implementing:

1. Run relevant tests.
2. Check for regressions.
3. Update documentation if necessary.
4. Summarize modified files.
5. Report known limitations honestly.

Never claim tests passed unless they were actually executed.

Never fabricate implementation status.

If requirements are ambiguous, identify the ambiguity instead of making major architectural assumptions.

# 15. Definition of Done

A feature is complete only when:

- It follows the architecture.
- Inputs are validated.
- Errors are handled.
- Financial correctness is maintained.
- Relevant tests pass.
- No secrets are exposed.
- Documentation is updated where necessary.
- Existing functionality is not unintentionally broken.

---

**Final Engineering Rule**

LedgerLens must be reliable before it becomes autonomous.

A simple, deterministic, evidence-backed investigation is more valuable than an impressive multi-agent workflow that produces unverified financial conclusions.