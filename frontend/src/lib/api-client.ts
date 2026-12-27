export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type DocumentType = "invoice_pdf" | "bank_statement_csv";
export type DocumentProcessingStatus =
  | "uploaded"
  | "queued"
  | "processing"
  | "completed"
  | "failed";

export interface DocumentMetadata {
  id: string;
  original_filename: string;
  document_type: DocumentType;
  file_size: number;
  mime_type: string;
  sha256_hash: string;
  processing_status: DocumentProcessingStatus;
  created_at: string;
  updated_at: string;
}

export interface Vendor {
  id: string;
  display_name: string;
  normalized_name: string;
  created_at: string;
  updated_at: string;
}

export interface Invoice {
  id: string;
  vendor: Vendor;
  invoice_number: string;
  invoice_date: string;
  due_date: string | null;
  currency: string;
  subtotal: string | null;
  tax_amount: string | null;
  total_amount: string;
  source_document_id: string;
  extraction_id: string;
  created_at: string;
  updated_at: string;
  items: InvoiceItem[];
}

export interface InvoiceItem {
  id: string;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  tax_amount: string | null;
  line_total: string | null;
}

export interface BankTransaction {
  id: string;
  transaction_date: string;
  description: string | null;
  reference_number: string | null;
  direction: "debit" | "credit";
  amount: string;
  currency: string;
  source_document_id: string;
  extraction_id: string;
  source_row_number: number;
  created_at: string;
}

export interface ReconciliationRun {
  id: string;
  status: "running" | "completed" | "failed";
  started_at: string;
  completed_at: string | null;
  algorithm_version: string;
  summary: Record<string, unknown>;
  error_details: Record<string, unknown> | null;
}

export interface ReconciliationCandidate {
  id: string;
  reconciliation_run_id: string;
  invoice_id: string | null;
  bank_transaction_id: string;
  proposed_amount: string | null;
  currency: string;
  matching_reasons: string[];
  matching_rule: string;
  matching_score: number;
  ambiguity_warnings: string[];
  status: "pending" | "allocated" | "rejected" | "left_unmatched";
  created_at: string;
  review_events: CandidateReviewEvent[];
}

export interface CandidateReviewEvent {
  id: string;
  action: "approved" | "rejected" | "left_unmatched";
  reviewer: string;
  notes: string | null;
  allocation_id: string | null;
  created_at: string;
}

export interface InvoicePayment {
  invoice_id: string;
  invoice_amount: string;
  allocated_amount: string;
  remaining_amount: string;
  currency: string;
  payment_status:
    | "unpaid"
    | "partially_paid"
    | "paid"
    | "overpaid"
    | "requires_review";
  allocations: PaymentAllocation[];
}

export interface PaymentAllocation {
  id: string;
  invoice_id: string;
  bank_transaction_id: string;
  allocated_amount: string;
  currency: string;
  allocation_type: "automatic" | "approved" | "manual";
  reconciliation_run_id: string;
  created_at: string;
}

export interface TransactionAllocationStatus {
  bank_transaction_id: string;
  transaction_amount: string;
  allocated_amount: string;
  remaining_amount: string;
  currency: string;
  allocation_status:
    | "fully_allocated"
    | "partially_allocated"
    | "unallocated"
    | "requires_review";
}

export interface CandidateReviewResponse {
  candidate: ReconciliationCandidate;
  event_id: string;
  action: "approved" | "rejected" | "left_unmatched";
  allocation: PaymentAllocation | null;
}

export interface CandidateReviewRequest {
  action: "approve" | "reject" | "leave_unmatched";
  allocated_amount?: string;
  reviewer?: string;
  notes?: string;
}

export type FindingType =
  | "duplicate_invoice"
  | "duplicate_payment"
  | "amount_mismatch"
  | "unmatched_payment"
  | "unusual_payment"
  | "overpayment"
  | "refund_or_reversal_review";
export type FindingSeverity = "low" | "medium" | "high" | "critical";
export type FindingStatus =
  | "open"
  | "under_review"
  | "confirmed"
  | "dismissed"
  | "resolved";

export interface FindingEvidence {
  id: string;
  source_type:
    | "vendor"
    | "invoice"
    | "bank_transaction"
    | "payment_allocation"
    | "document"
    | "document_extraction"
    | "reconciliation_candidate"
    | "reconciliation_run"
    | "anomaly_detection_run";
  source_entity_type: string;
  source_entity_id: string;
  evidence_type:
    | "vendor"
    | "invoice"
    | "bank_transaction"
    | "payment_allocation"
    | "source_document"
    | "source_pdf_page"
    | "source_csv_row"
    | "extraction_result"
    | "reconciliation_candidate"
    | "reconciliation_run"
    | "anomaly_detection_run"
    | "detection_rule_output";
  vendor_id: string | null;
  invoice_id: string | null;
  bank_transaction_id: string | null;
  payment_allocation_id: string | null;
  document_id: string | null;
  document_extraction_id: string | null;
  reconciliation_candidate_id: string | null;
  reconciliation_run_id: string | null;
  anomaly_detection_run_id: string | null;
  source_document_id: string | null;
  source_extraction_id: string | null;
  source_document_hash: string | null;
  source_extraction_version: number | null;
  description: string;
  source_field: string | null;
  page_number: number | null;
  source_row_number: number | null;
  quoted_text: string | null;
  structured_data: Record<string, unknown> | null;
  expected_value: string | null;
  observed_value: string | null;
  created_at: string;
}

export interface FindingStatusEvent {
  id: string;
  from_status: FindingStatus;
  to_status: FindingStatus;
  reviewer: string;
  note: string | null;
  changed_at: string;
}

export interface FindingOccurrence {
  id: string;
  detection_run_id: string;
  context_snapshot: Record<string, unknown>;
  observed_at: string;
}

export interface Finding {
  id: string;
  finding_type: FindingType;
  severity: FindingSeverity;
  status: FindingStatus;
  title: string;
  description: string;
  vendor_id: string | null;
  invoice_id: string | null;
  bank_transaction_id: string | null;
  reconciliation_run_id: string | null;
  detection_run_id: string;
  rule_id: string;
  rule_version: string;
  evidence_summary: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  evidence: FindingEvidence[];
  status_events: FindingStatusEvent[];
  occurrences: FindingOccurrence[];
}

export type FindingEvidencePage = PaginatedResponse<FindingEvidence>;

export interface FindingStatusUpdate {
  status: FindingStatus;
  reviewer?: string;
  note?: string;
}

export interface AnomalyDetectionRuleSkip {
  status: string;
  reason?: string | null;
  minimum_prior_payments?: number;
  vendors_with_insufficient_history?: number;
}

export interface AnomalyDetectionRunSummary {
  finding_count?: number;
  new_findings?: number;
  previously_detected_findings?: number;
  dismissed_findings_preserved?: number;
  findings_by_type?: Record<string, number>;
  rule_skips?: Record<string, AnomalyDetectionRuleSkip>;
}

export interface AnomalyDetectionRun {
  id: string;
  status: "running" | "completed" | "failed";
  rule_set_version: string;
  started_at: string;
  completed_at: string | null;
  summary: AnomalyDetectionRunSummary;
  error_details: Record<string, unknown> | null;
}

export type InvestigationStatus =
  | "running"
  | "completed"
  | "completed_with_evidence"
  | "completed_insufficient_evidence"
  | "partially_investigated"
  | "failed";

export interface InvestigationMaterialClaim {
  statement: string;
  evidence_ids: string[];
  record_ids: string[];
}

export interface InvestigationFindingReviewed {
  finding_id: string;
  status: FindingStatus;
  assessment: string;
}

export interface InvestigationEvidenceExamined {
  evidence_id: string;
  relevance: string;
}

export interface InvestigationSynthesis {
  summary: InvestigationMaterialClaim;
  findings_reviewed: InvestigationFindingReviewed[];
  evidence_examined: InvestigationEvidenceExamined[];
  observations: InvestigationMaterialClaim[];
  possible_explanations: InvestigationMaterialClaim[];
  unverified_hypotheses: InvestigationMaterialClaim[];
  unresolved_questions: string[];
  recommended_human_review_actions: string[];
  limitations: string[];
}

export interface Investigation {
  id: string;
  user_question: string;
  status: InvestigationStatus;
  related_finding_ids: string[];
  workflow_version: string;
  model_name: string;
  final_report: InvestigationSynthesis | null;
  execution_metadata: Record<string, unknown>;
  error_summary: Record<string, unknown> | null;
  started_at: string;
  completed_at: string | null;
}

export interface InvestigationReportFindingOverview {
  finding_id: string;
  title: string;
  finding_type: string;
  severity: FindingSeverity;
  review_status: FindingStatus;
}

export interface InvestigationReportRecordReference {
  record_type: "vendor" | "invoice" | "bank_transaction";
  record_id: string;
  label: string;
  amount: string | null;
  currency: string | null;
  transaction_date: string | null;
  direction: "debit" | "credit" | null;
  source_row_number: number | null;
}

export interface InvestigationReportEvidenceCitation {
  evidence_id: string;
  finding_id: string;
  evidence_type: string;
  source_entity_type: string;
  source_entity_id: string;
  source_document_id: string | null;
  source_extraction_id: string | null;
  source_page_number: number | null;
  source_row_number: number | null;
  description: string;
  source_field: string | null;
  expected_value: string | null;
  observed_value: string | null;
  quoted_text: string | null;
}

export interface InvestigationReportFindingAnalysis {
  finding_id: string;
  title: string;
  finding_type: string;
  severity: FindingSeverity;
  review_status: FindingStatus;
  rule_id: string;
  rule_version: string;
  review_explanation: string;
  related_records: InvestigationReportRecordReference[];
  expected_amount: string | null;
  observed_amount: string | null;
  difference_amount: string | null;
  currency: string | null;
  evidence_ids: string[];
  record_ids: string[];
  verification_status: "evidence_cited" | "evidence_unavailable";
}

export interface InvestigationReportDocument {
  title: string;
  investigation_id: string;
  version: number;
  generated_at: string;
  investigation_objective: string;
  executive_summary: InvestigationMaterialClaim;
  verified_observations: InvestigationMaterialClaim[];
  findings_overview: InvestigationReportFindingOverview[];
  detailed_finding_analysis: InvestigationReportFindingAnalysis[];
  evidence_references: InvestigationReportEvidenceCitation[];
  potential_explanations: InvestigationMaterialClaim[];
  unverified_hypotheses: InvestigationMaterialClaim[];
  unresolved_questions: string[];
  recommended_human_review_actions: string[];
  limitations_and_disclaimers: string[];
}

export interface InvestigationReportResponse {
  investigation_id: string;
  status: InvestigationStatus;
  report: InvestigationReportDocument;
  error_summary: Record<string, unknown> | null;
  completed_at: string;
}

export interface InvestigationCreateRequest {
  user_question: string;
  finding_ids?: string[];
}

export interface DashboardData {
  invoiceCount: number;
  transactionCount: number;
  reconciliationRuns: ReconciliationRun[];
  openFindings: Finding[];
  openFindingCount: number;
  investigations: Investigation[];
}

export type ExtractionStatus =
  | "completed"
  | "partial"
  | "needs_ocr"
  | "awaiting_ai"
  | "failed";

export interface ExtractedPdfPage {
  page_number: number;
  text: string;
}

export interface ExtractedInvoiceLineItem {
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  tax_amount: string | null;
  line_total: string | null;
}

export interface ExtractedInvoiceEvidence {
  field_name: string;
  page_number: number;
  snippet: string;
}

export interface ValidatedInvoiceExtraction {
  invoice_number: string | null;
  vendor_name: string | null;
  invoice_date: string | null;
  due_date: string | null;
  currency: string | null;
  subtotal: string | null;
  tax_amount: string | null;
  total_amount: string | null;
  purchase_order_number: string | null;
  line_items: ExtractedInvoiceLineItem[];
  field_evidence: ExtractedInvoiceEvidence[];
}

export interface ExtractedCsvRow {
  source_row_number: number;
  source_values?: Record<string, string>;
  source_cells?: string[];
  transaction_date: string | null;
  description: string | null;
  reference_number: string | null;
  direction: "debit" | "credit" | null;
  amount: string | null;
  currency: string | null;
  status: "parsed" | "invalid";
  errors: string[];
}

export interface DocumentExtractionMetadata {
  id: string;
  document_id: string;
  extraction_version: number;
  extraction_status: ExtractionStatus;
  raw_extraction: Record<string, unknown>;
  validation_errors: Record<string, unknown>[];
  extracted_at: string;
  created_at: string;
}

export interface NormalizationRowResult {
  source_row_number: number | null;
  canonical_record_id: string | null;
  status: "created" | "already_normalized" | "skipped";
  errors: string[];
  duplicate_invoice_ids: string[];
}

export interface DocumentNormalizationResult {
  document_id: string;
  extraction_id: string;
  extraction_version: number;
  document_type: DocumentType;
  created_count: number;
  existing_count: number;
  skipped_count: number;
  results: NormalizationRowResult[];
}

export interface AuthenticatedUser {
  id: string;
  clerk_user_id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  image_url: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
    public readonly documentId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getApiBaseUrl(): string {
  if (!process.env.NEXT_PUBLIC_API_BASE_URL?.trim()) {
    throw new Error(
      "NEXT_PUBLIC_API_BASE_URL is not configured. Set it in the frontend environment and restart Next.js.",
    );
  }

  return "/backend";
}

type AuthTokenProvider = () => Promise<string | null>;

let authTokenProvider: AuthTokenProvider | null = null;
let authReadyPromise: Promise<void> | null = null;

export function setAuthTokenProvider(provider: AuthTokenProvider | null) {
  authTokenProvider = provider;
}

export function setAuthReadyPromise(promise: Promise<void> | null) {
  authReadyPromise = promise;
}

async function buildRequestHeaders(
  initHeaders?: HeadersInit,
  accept = "application/json",
): Promise<Headers> {
  const headers = new Headers(initHeaders);
  if (!headers.has("Accept")) {
    headers.set("Accept", accept);
  }
  if (!headers.has("Authorization")) {
    if (authReadyPromise) {
      await authReadyPromise;
    }
    if (authTokenProvider) {
      const token = await authTokenProvider();
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
    }
  }
  return headers;
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const normalizedPath = path.replace(/^\/+/, "");
  const headers = await buildRequestHeaders(init?.headers, "application/json");
  const apiBaseUrl = getApiBaseUrl();
  let response: Response;

  try {
    response = await fetch(`${apiBaseUrl}/${normalizedPath}`, {
      ...init,
      headers,
    });
  } catch {
    throw new Error(
      "Could not connect to the LedgerLens API. Check the backend service and API URL.",
    );
  }

  if (!response.ok) {
    let message = `API request failed with status ${response.status}`;
    let code: string | undefined;
    let documentId: string | undefined;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        Array.isArray(body.detail)
      ) {
        const validationMessages = body.detail
          .flatMap((item) =>
            typeof item === "object" &&
            item !== null &&
            "msg" in item &&
            typeof item.msg === "string"
              ? [item.msg]
              : [],
          )
          .join("; ");
        if (validationMessages) message = validationMessages;
      }
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body
      ) {
        const detail = body.detail;
        if (typeof detail === "string") {
          message = detail;
        } else if (typeof detail === "object" && detail !== null) {
          if ("message" in detail && typeof detail.message === "string") {
            message = detail.message;
          }
          if ("code" in detail && typeof detail.code === "string") {
            code = detail.code;
          }
          if (
            "document_id" in detail &&
            typeof detail.document_id === "string"
          ) {
            documentId = detail.document_id;
          }
        }
      }
    } catch {
      // Use the status message for non-JSON error responses.
    }
    throw new ApiError(message, response.status, code, documentId);
  }

  return (await response.json()) as T;
}

export const apiClient = {
  get: <T>(path: string, init?: Omit<RequestInit, "method">) =>
    request<T>(path, { ...init, method: "GET" }),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  postForm: <T>(path: string, formData: FormData) =>
    request<T>(path, {
      method: "POST",
      body: formData,
    }),
  postEmpty: <T>(path: string) =>
    request<T>(path, {
      method: "POST",
    }),
};

export function getFindings({
  limit = 20,
  offset = 0,
  findingType,
  severity,
  status,
}: {
  limit?: number;
  offset?: number;
  findingType?: FindingType;
  severity?: FindingSeverity;
  status?: FindingStatus;
} = {}): Promise<PaginatedResponse<Finding>> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (findingType) query.set("finding_type", findingType);
  if (severity) query.set("severity", severity);
  if (status) query.set("status", status);
  return apiClient.get(`anomalies?${query.toString()}`);
}

export function getFinding(findingId: string): Promise<Finding> {
  return apiClient.get(`anomalies/${encodeURIComponent(findingId)}`);
}

export function getFindingEvidence({
  findingId,
  limit = 20,
  offset = 0,
}: {
  findingId: string;
  limit?: number;
  offset?: number;
}): Promise<FindingEvidencePage> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(
    `anomalies/${encodeURIComponent(findingId)}/evidence?${query.toString()}`,
  );
}

export function updateFindingStatus(
  findingId: string,
  requestBody: FindingStatusUpdate,
): Promise<Finding> {
  return apiClient.patch(
    `anomalies/${encodeURIComponent(findingId)}/status`,
    requestBody,
  );
}

export function getAnomalyDetectionRuns({
  limit = 10,
  offset = 0,
}: {
  limit?: number;
  offset?: number;
} = {}): Promise<PaginatedResponse<AnomalyDetectionRun>> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(`anomalies/runs?${query.toString()}`);
}

export function runAnomalyDetection(): Promise<AnomalyDetectionRun> {
  return apiClient.post("anomalies/detect", {});
}

export function getInvestigations({
  limit = 20,
  offset = 0,
  status,
}: {
  limit?: number;
  offset?: number;
  status?: InvestigationStatus;
} = {}): Promise<PaginatedResponse<Investigation>> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (status) query.set("status", status);
  return apiClient.get(`investigations?${query.toString()}`);
}

export function createInvestigation(
  requestBody: InvestigationCreateRequest,
): Promise<Investigation> {
  return apiClient.post("investigations", requestBody);
}

export function retryInvestigation(
  investigationId: string,
): Promise<Investigation> {
  return apiClient.postEmpty(
    `investigations/${encodeURIComponent(investigationId)}/retry`,
  );
}

export function getInvestigation(
  investigationId: string,
): Promise<Investigation> {
  return apiClient.get(
    `investigations/${encodeURIComponent(investigationId)}`,
  );
}

export function getInvestigationReport(
  investigationId: string,
): Promise<InvestigationReportResponse> {
  return apiClient.get(
    `investigations/${encodeURIComponent(investigationId)}/report`,
  );
}

export async function getInvestigationReportMarkdown(
  investigationId: string,
): Promise<string> {
  const apiBaseUrl = getApiBaseUrl();
  const path = `investigations/${encodeURIComponent(investigationId)}/report/markdown`;
  const headers = await buildRequestHeaders(undefined, "text/markdown");
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}/${path}`, {
      method: "GET",
      headers,
    });
  } catch {
    throw new Error(
      "Could not connect to the LedgerLens API. Check the backend service and API URL.",
    );
  }

  if (!response.ok) {
    let message = `API request failed with status ${response.status}`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        message = body.detail;
      }
    } catch {
      // Use the status message for non-JSON error responses.
    }
    throw new ApiError(message, response.status);
  }

  return response.text();
}

export function getDocuments({
  limit = 20,
  offset = 0,
}: {
  limit?: number;
  offset?: number;
} = {}): Promise<PaginatedResponse<DocumentMetadata>> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(`documents?${query.toString()}`);
}

export function getDocument(documentId: string): Promise<DocumentMetadata> {
  return apiClient.get(`documents/${encodeURIComponent(documentId)}`);
}

export function extractDocument(
  documentId: string,
  force = false,
): Promise<DocumentExtractionMetadata> {
  const query = new URLSearchParams();

  if (force) query.set("force", "true");

  const suffix = query.size ? `?${query.toString()}` : "";

  return apiClient.postEmpty(
    `documents/${encodeURIComponent(documentId)}/extract${suffix}`,
  );
}

export function getDocumentExtractions(
  documentId: string,
): Promise<DocumentExtractionMetadata[]> {
  return apiClient.get(
    `documents/${encodeURIComponent(documentId)}/extractions`,
  );
}

export function normalizeDocument(
  documentId: string,
): Promise<DocumentNormalizationResult> {
  return apiClient.postEmpty(
    `documents/${encodeURIComponent(documentId)}/normalize`,
  );
}

export function getInvoicesByDocument(
  documentId: string,
): Promise<PaginatedResponse<Invoice>> {
  const query = new URLSearchParams({
    source_document_id: documentId,
    limit: "20",
    offset: "0",
  });
  return apiClient.get(`invoices?${query.toString()}`);
}

export function getTransactionsByDocument(
  documentId: string,
  {
    limit = 20,
    offset = 0,
  }: {
    limit?: number;
    offset?: number;
  } = {},
): Promise<PaginatedResponse<BankTransaction>> {
  const query = new URLSearchParams({
    source_document_id: documentId,
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(`transactions?${query.toString()}`);
}

export function getReconciliationRuns({
  limit = 20,
  offset = 0,
}: {
  limit?: number;
  offset?: number;
} = {}): Promise<PaginatedResponse<ReconciliationRun>> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(`reconciliation/runs?${query.toString()}`);
}

export function startReconciliation(
  dateWindowDays: number,
): Promise<ReconciliationRun> {
  return apiClient.post("reconciliation/run", {
    date_window_days: dateWindowDays,
  });
}

export function getReconciliationRun(
  runId: string,
): Promise<ReconciliationRun> {
  return apiClient.get(`reconciliation/runs/${encodeURIComponent(runId)}`);
}

export function getReconciliationCandidates({
  runId,
  limit = 20,
  offset = 0,
}: {
  runId: string;
  limit?: number;
  offset?: number;
}): Promise<PaginatedResponse<ReconciliationCandidate>> {
  const query = new URLSearchParams({
    run_id: runId,
    limit: String(limit),
    offset: String(offset),
  });
  return apiClient.get(`reconciliation/candidates?${query.toString()}`);
}

export function reviewReconciliationCandidate(
  candidateId: string,
  requestBody: CandidateReviewRequest,
): Promise<CandidateReviewResponse> {
  return apiClient.post(
    `reconciliation/candidates/${encodeURIComponent(candidateId)}/review`,
    requestBody,
  );
}

export function getInvoice(invoiceId: string): Promise<Invoice> {
  return apiClient.get(`invoices/${encodeURIComponent(invoiceId)}`);
}

export function getBankTransaction(
  transactionId: string,
): Promise<BankTransaction> {
  return apiClient.get(`transactions/${encodeURIComponent(transactionId)}`);
}

export function getInvoicePayments(
  invoiceId: string,
): Promise<InvoicePayment> {
  return apiClient.get(
    `invoices/${encodeURIComponent(invoiceId)}/payments`,
  );
}

export function getTransactionAllocationStatus(
  transactionId: string,
): Promise<TransactionAllocationStatus> {
  return apiClient.get(
    `reconciliation/transactions/${encodeURIComponent(transactionId)}/status`,
  );
}

export async function uploadDocument(file: File): Promise<DocumentMetadata> {
  const extension = file.name.split(".").pop()?.toLowerCase();
  const contentType =
    extension === "pdf"
      ? "application/pdf"
      : extension === "csv"
        ? "text/csv"
        : "";
  if (!contentType) {
    throw new Error("Choose a PDF invoice or CSV bank statement.");
  }

  const formData = new FormData();
  formData.append("file", new Blob([file], { type: contentType }), file.name);
  return apiClient.postForm("documents/upload", formData);
}

export interface HealthCheckResponse {
  status: string;
}

export interface DatabaseHealthResponse {
  status: string;
  database: string;
}

export interface GeneralRuntimeSettings {
  application_name: string;
  application_version: string;
  environment: string | null;
}

export interface AiRuntimeSettings {
  provider: string;
  api_key_configured: boolean;
  extraction_model: string;
  investigation_model: string;
  gemini_timeout_seconds: number;
  investigation_timeout_seconds: number;
  invoice_extraction_prompt_version: string;
}

export interface ProcessingRuntimeSettings {
  supported_document_types: string[];
  supported_file_extensions: string[];
  max_upload_size_bytes: number;
  pdf_text_extraction_available: boolean;
  ocr_available: boolean;
  ai_extraction_enabled: boolean;
  invoice_total_tolerance: string;
  investigation_max_findings: number;
  investigation_max_tool_calls: number;
}

export interface StorageRuntimeSettings {
  storage_backend: string;
  upload_storage_configured: boolean;
  data_retention_policy: string | null;
}

export interface RuntimeSettings {
  general: GeneralRuntimeSettings;
  ai: AiRuntimeSettings;
  processing: ProcessingRuntimeSettings;
  storage: StorageRuntimeSettings;
}

export function getApiHealth(): Promise<HealthCheckResponse> {
  return apiClient.get("health");
}

export function getDatabaseHealth(): Promise<DatabaseHealthResponse> {
  return apiClient.get("health/db");
}

export function getRuntimeSettings(): Promise<RuntimeSettings> {
  return apiClient.get("settings");
}

export function getAuthenticatedUser(): Promise<AuthenticatedUser> {
  return apiClient.get("auth/me");
}

export async function getDashboardData(): Promise<DashboardData> {
  const [invoices, transactions, runs, findings, investigations] =
    await Promise.all([
      apiClient.get<PaginatedResponse<Invoice>>("invoices?limit=1&offset=0"),
      apiClient.get<PaginatedResponse<BankTransaction>>(
        "transactions?limit=1&offset=0",
      ),
      apiClient.get<PaginatedResponse<ReconciliationRun>>(
        "reconciliation/runs?limit=3&offset=0",
      ),
      apiClient.get<PaginatedResponse<Finding>>(
        "anomalies?status=open&limit=5&offset=0",
      ),
      apiClient.get<PaginatedResponse<Investigation>>(
        "investigations?limit=3&offset=0",
      ),
    ]);

  return {
    invoiceCount: invoices.total,
    transactionCount: transactions.total,
    reconciliationRuns: runs.items,
    openFindings: findings.items,
    openFindingCount: findings.total,
    investigations: investigations.items,
  };
}
