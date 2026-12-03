# LedgerLens — Project Specification

> **Status:** Phases 1–12B and the initial API-connected dashboard are implemented: application/database foundations, synthetic data, document ingestion and extraction, canonical normalization, deterministic payment reconciliation, evidence-backed anomaly detection, an evidence/audit read layer, a bounded supervised investigation workflow with deterministic linked-record retrieval and citation-validated synthesis, persisted JSON/Markdown investigation reports, a dashboard reading existing backend API data, document upload/listing, reconciliation run review, anomaly/finding review, and investigation create/list/detail. Authentication remains out of scope.

## 1. Project Overview

**LedgerLens** is an AI-powered financial investigation assistant that helps small and medium-sized businesses identify suspicious financial transactions, investigate payment discrepancies, and generate evidence-backed reports.

It enables ordinary business operators to perform preliminary financial investigations without requiring specialized forensic accounting expertise.

**Tagline:** Financial expertise, accessible to everyone.

**Hackathon Track:** C1 — The $15-an-hour expert.

---

## 2. Problem Statement

Small and medium-sized businesses process numerous supplier invoices and bank transactions.

Identifying duplicate payments, mismatched amounts, unmatched transactions, and other financial irregularities often requires manual work and financial expertise.

Many businesses cannot afford dedicated financial analysts or forensic accountants for routine investigations.

As a result:

- Duplicate supplier payments may go unnoticed.
- Invoice and bank statement reconciliation is time-consuming.
- Financial discrepancies are difficult to investigate.
- Evidence is scattered across PDFs, spreadsheets, and bank statements.
- Non-technical employees struggle to understand financial irregularities.

LedgerLens aims to reduce this expertise bottleneck.

---

## 3. Proposed Solution

The MVP is intended to provide an AI-assisted investigation workflow.

In the planned workflow, users upload supplier invoices and bank statements. The system extracts financial information, normalizes records, reconciles invoices against transactions, identifies potential anomalies, and investigates suspicious cases.

Users would receive structured findings with supporting evidence and explanations.

The target system combines deterministic financial calculations with AI-assisted investigation and reporting.

### Core Principle

- Python calculates.
- PostgreSQL stores the source of truth.
- AI agents investigate and explain.
- Evidence supports every finding.
- Humans make final decisions.

---

## 4. Target Users

### Primary Users

1. Small and medium-sized business owners.
2. Office administrators.
3. Finance and accounting operators.
4. Employees responsible for supplier payments.
5. Business operators without specialized financial investigation expertise.

### User Persona

**Example: Office Administrator**

An office administrator manages supplier invoices and payments for a manufacturing business.

They receive dozens of invoices and process multiple bank transactions every month.

They want to answer:

- Have we paid the same invoice twice?
- Are there duplicate supplier payments?
- Which invoices have not been paid?
- Are there payment amount discrepancies?
- Which transactions need manual investigation?

LedgerLens should help them answer these questions without requiring advanced accounting knowledge.

---

## 5. Core Features

### 5.1 Document Ingestion

- Upload PDF supplier invoices.
- Upload CSV bank statements.
- Validate file formats and sizes.
- Calculate document hashes.
- Track document processing status.

### 5.2 AI-Powered Data Extraction

- Extract invoice numbers.
- Extract supplier information.
- Extract invoice dates.
- Extract line items and total amounts.
- Extract bank transaction details.
- Validate extracted information using structured schemas.
- Preserve original extraction output for auditing.

### 5.3 Financial Reconciliation

- Deterministically match invoice references against debit transactions.
- Rank amount/date/vendor candidates for human review; matching scores are not probabilities.
- Support partial and split payments and one transaction allocated across multiple invoices.
- Preserve unmatched transaction balances and identify possible duplicate-payment candidates.
- Keep refunds and reversals separate from eligible invoice payments.
- Calculate invoice and transaction payment status from recorded allocations.

### 5.4 Anomaly Detection

Implemented deterministic candidate categories:

- Duplicate invoices.
- Potential duplicate payments.
- Amount mismatches and overpayments.
- Unmatched supplier-like payments.
- Unusual allocated payment amounts when sufficient vendor history exists.
- Unexplained refunds or reversals supported by transaction narration.

Findings reference stored canonical records, preserve detection-run context and review decisions, and do not declare fraud. Partial/split payments are normal reconciliation outcomes, not anomalies by themselves. Anomaly detection does not use Gemini or LangGraph.

### 5.5 AI Investigation

The implemented bounded LangGraph workflow investigates existing findings by retrieving their evidence and related records through allowlisted, read-only tools. It deterministically fetches linked invoices, bank transactions, payment allocations, reconciliation runs/candidates, and evidence before Gemini synthesizes a result. Empty source context fails as inconclusive rather than completing with unsupported financial claims. Gemini creates a structured plan and synthesis; a separate deterministic report service turns the persisted synthesis, findings, and evidence into cited JSON and Markdown. Deterministic services remain responsible for financial calculations. The synchronous API persists investigation and report lifecycle data in the audit feed. The initial frontend dashboard consumes existing paginated APIs for invoice/transaction totals, reconciliation run summaries, open findings, and investigations. The Documents page uses the existing document listing and upload endpoints. The Reconciliation page supports run execution, paginated run/candidate review, and existing candidate decision endpoints. The Anomalies page lists global findings with category, severity, and review-status filters; it displays stored evidence citations and linked canonical records, and offers only backend-allowed, audited status transitions. Confirming a finding records a reviewer-confirmed discrepancy, not a fraud verdict. The Investigations page supports synchronous creation, paginated listing, and detail retrieval; it displays the persisted workflow synthesis, selected findings, evidence citations, execution metadata, and safe failure summary. Completed investigations expose a report panel that retrieves or creates the backend-persisted immutable JSON snapshot and supports the existing Markdown download; finding review state may change after generation and the UI does not present the snapshot as real-time status. No PDF export or report-regeneration endpoint is exposed. Create requests remain open until the workflow returns. Run summaries are completion snapshots; linked canonical payment data and review state are current values. The API does not expose run-specific unmatched invoice IDs.

The workflow does not run reconciliation or anomaly detection, write financial records, change finding review status, execute arbitrary SQL, or declare fraud. It bounds finding selection, evidence retrieval, tool calls, and graph execution. Synthesis distinguishes verified observations, possible explanations, and unverified hypotheses; every material claim cites an actually retrieved canonical record, and evidence citations must exist in the retrieved evidence set. Missing or conflicting records are disclosed rather than treated as proof of wrongdoing. Gemini does not calculate financial amounts or exposure; quantified exposure is reported only when a deterministic value is supplied by retrieved data. Insufficient records must produce an explicit inconclusive statement. Reports are generated on first retrieval for completed investigations and stored as immutable versions. A dashboard for starting investigations and viewing their reports remains unimplemented.

### 5.6 Evidence-Based Reporting

Every finding should include:

- Finding category.
- Severity.
- Potential financial exposure.
- Relevant invoice reference.
- Relevant bank transaction reference.
- Source document.
- Page or row reference where available.
- Explanation.
- Investigation status.

---

## 6. MVP Scope

The hackathon MVP is planned as one isolated synthetic demonstration dataset and a financial investigation workflow. Authentication and multi-tenancy are out of scope.

### Included

- PDF invoice ingestion.
- CSV bank statement ingestion.
- Gemini-powered structured extraction.
- Pydantic validation.
- PostgreSQL financial data storage.
- Deterministic invoice-payment reconciliation.
- Initial anomaly detection.
- LangGraph-based supervised investigation workflow.
- Evidence-backed findings.
- Investigation dashboard.
- Structured investigation reports.

### Explicitly Excluded

To maintain a realistic hackathon scope, the following are not part of the initial MVP:

- Multi-tenant architecture.
- User authentication and role management.
- Subscription and billing.
- Direct banking integrations.
- Payment execution.
- Automatic accounting ledger modifications.
- Tax filing.
- Autonomous financial decisions.
- Fraud verdicts.
- Advanced predictive financial analytics.

These features may be considered in future versions.

---

## 7. Planned Agent Responsibilities

The following specialized-agent decomposition remains conceptual. Phase 10 implements one bounded StateGraph with planning and synthesis steps, not these separate agents.

### Supervisor Agent

- Understand investigation requests.
- Classify investigation type.
- Create bounded investigation plans.
- Route tasks to appropriate agents.

### Document Agent

- Process extracted document information.
- Validate structured financial data.
- Identify missing or inconsistent fields.

### Reconciliation Agent

- Coordinate deterministic reconciliation services.
- Review matching results.
- Identify transactions requiring further investigation.

### Investigation Agent

- Investigate suspicious candidates.
- Retrieve relevant financial records.
- Collect supporting evidence.
- Produce structured investigation findings.

### Reporting Agent

- Generate understandable investigation reports.
- Summarize verified findings.
- Explain supporting evidence.
- Highlight cases requiring human review.

**Important:** Agents cannot independently modify canonical financial records or execute arbitrary SQL queries.

---

## 8. Financial Data Integrity

Financial correctness is a primary system requirement.

1. Monetary calculations must use Python `Decimal`.
2. PostgreSQL monetary fields must use `NUMERIC(18,2)` where two decimal places are appropriate.
3. Floating-point arithmetic must not be used for financial calculations.
4. Original extracted values must be preserved.
5. Extracted data must be validated before entering canonical financial tables.
6. Reconciliation must be deterministic and reproducible.
7. Candidate matching scores must not be represented as proof of fraud.
8. Every finding must be traceable to source records.
9. Financial transactions must account for debit, credit, reversals, and refunds.
10. AI-generated reports must be grounded in verified investigation results.

---

## 9. Non-Goals and Limitations

LedgerLens is a preliminary financial investigation assistant.

It does not:

- Replace professional accountants.
- Guarantee fraud detection.
- Establish criminal intent.
- Provide legal or tax advice.
- Guarantee that every financial anomaly will be detected.
- Verify whether goods or services were actually delivered.
- Confirm that a supplier is fraudulent.

Its purpose is to identify potential irregularities and make financial investigation more accessible.

All significant findings require appropriate human review.

---

## 10. Success Criteria

The MVP will be evaluated against the following criteria:

### Functional Correctness

- Successfully ingest supported PDF and CSV files.
- Extract structured financial information.
- Reconcile known invoice-payment relationships.
- Detect planted anomalies in the evaluation dataset.
- Avoid flagging valid partial payments and reversals as duplicate payments.

### Explainability

- Every finding has traceable supporting evidence.
- Users can understand why a transaction was flagged.
- The system distinguishes confirmed data from uncertain candidates.

### Accessibility

- A non-specialist can upload documents and start an investigation.
- Findings are understandable without technical or forensic accounting knowledge.
- The system communicates uncertainty clearly.

### Reliability

- Financial calculations are deterministic.
- Invalid extracted data is rejected or sent for review.
- Investigation failures are recorded.
- Reports are reproducible from stored records.

---

## 11. Demonstration Scenario

The primary hackathon demonstration:

1. An office administrator uploads 30 supplier invoices and a bank statement.
2. LedgerLens extracts and normalizes the financial information.
3. The reconciliation engine matches invoices against bank transactions.
4. The anomaly detection engine identifies suspicious candidates.
5. The supervised investigation workflow reviews selected findings and retrieved evidence.
6. LedgerLens generates a structured report with evidence citations and explanations.
7. The administrator reviews the findings and decides which cases need further attention.

Example user question:

**"Can you check whether we have made any duplicate supplier payments?"**

Expected output:

- Potential duplicate payment candidates.
- Related supplier and invoice details.
- Matching bank transaction references.
- Transaction amounts and dates.
- Supporting document references.
- Explanation of why each candidate was flagged.
- Recommended next steps for human review.

---

## 12. Development Philosophy

LedgerLens follows these engineering principles:

- Modular monolithic architecture.
- Separation of business logic and AI orchestration.
- Deterministic financial calculations.
- Structured LLM outputs.
- Evidence-first investigations.
- Explicit validation at system boundaries.
- Testable and maintainable components.
- Minimal dependencies.
- No unnecessary abstraction.
- Human oversight for financial decisions.

---

## 13. Future Roadmap

Potential future capabilities:

- Additional bank statement formats.
- Excel invoice and transaction imports.
- Purchase order reconciliation.
- Goods receipt reconciliation.
- GST invoice validation.
- Vendor risk analysis.
- Multi-company workspaces.
- Authentication and access control.
- Audit and compliance reporting.
- Integration with accounting platforms.

These are future possibilities, not commitments for the hackathon MVP.

---

## 14. Final Product Definition

LedgerLens is intended to help ordinary business operators investigate potential financial irregularities, payment discrepancies, and the evidence behind them.

**The objective is not to replace financial experts. It is to make their expertise more accessible.**