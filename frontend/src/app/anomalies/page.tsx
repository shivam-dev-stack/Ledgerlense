"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  FileSearch,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import {
  AnomalyDetectionRunCard,
  RunAnomalyDetectionButton,
} from "@/components/anomalies/detection-run-summary";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { EmptyState } from "@/components/dashboard/empty-state";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  getAnomalyDetectionRuns,
  getBankTransaction,
  getFinding,
  getFindingEvidence,
  getFindings,
  getInvoice,
  runAnomalyDetection,
  updateFindingStatus,
  type AnomalyDetectionRun,
  type Finding,
  type FindingEvidence,
  type FindingSeverity,
  type FindingStatus,
  type FindingType,
  type Invoice,
  type BankTransaction,
} from "@/lib/api-client";
import { formatCurrencyAmount } from "@/lib/formatters";

const PAGE_SIZE = 20;

const FINDING_TYPES: { value: FindingType; label: string }[] = [
  { value: "duplicate_invoice", label: "Duplicate invoice candidate" },
  { value: "duplicate_payment", label: "Potential duplicate payment" },
  { value: "amount_mismatch", label: "Amount mismatch" },
  { value: "unmatched_payment", label: "Unmatched supplier-like payment" },
  { value: "unusual_payment", label: "Unusual payment amount" },
  { value: "overpayment", label: "Overpayment" },
  { value: "refund_or_reversal_review", label: "Refund or reversal review" },
];

const SEVERITIES: FindingSeverity[] = ["low", "medium", "high", "critical"];
const STATUSES: FindingStatus[] = [
  "open",
  "under_review",
  "confirmed",
  "dismissed",
  "resolved",
];

const ALLOWED_TRANSITIONS: Record<FindingStatus, FindingStatus[]> = {
  open: ["under_review", "confirmed", "dismissed", "resolved"],
  under_review: ["open", "confirmed", "dismissed", "resolved"],
  confirmed: ["under_review", "resolved"],
  dismissed: ["open", "under_review"],
  resolved: ["open", "under_review"],
};

const REVIEW_ACTION_LABELS: Record<FindingStatus, string> = {
  open: "Reopen",
  under_review: "Move to review",
  confirmed: "Confirm discrepancy",
  dismissed: "Dismiss finding",
  resolved: "Mark resolved",
};

type DetailRecords = {
  invoice: Invoice | null;
  transaction: BankTransaction | null;
  unavailable: string[];
};

function formatStatus(value: string) {
  return value
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
}

function findingAmount(finding: Finding): string | null {
  const keys: Partial<Record<FindingType, string[]>> = {
    duplicate_payment: ["observed_amount", "expected_amount"],
    amount_mismatch: ["unapplied_amount"],
    unmatched_payment: ["transaction_amount"],
    unusual_payment: ["observed_amount"],
    overpayment: ["excess_amount"],
    refund_or_reversal_review: ["amount"],
  };
  const currency = finding.evidence_summary.currency;
  if (typeof currency !== "string" || !/^[A-Z]{3}$/.test(currency)) {
    return null;
  }
  for (const key of keys[finding.finding_type] ?? []) {
    const value = finding.evidence_summary[key];
    if (typeof value === "string" && /^-?\d+(?:\.\d{1,2})?$/.test(value)) {
      return formatCurrencyAmount(value, currency);
    }
  }
  return null;
}

function findingReferences(finding: Finding) {
  const references = [
    finding.vendor_id ? `Vendor ${finding.vendor_id.slice(0, 8)}` : null,
    finding.invoice_id ? `Invoice ${finding.invoice_id.slice(0, 8)}` : null,
    finding.bank_transaction_id
      ? `Transaction ${finding.bank_transaction_id.slice(0, 8)}`
      : null,
  ].filter((value): value is string => value !== null);
  return references.length ? references.join(" · ") : "No linked canonical record IDs";
}

function requestError(error: unknown) {
  return error instanceof Error
    ? error.message
    : "The findings service could not complete the request.";
}

function isConfirmationRequired(status: FindingStatus) {
  return (
    status === "confirmed" || status === "dismissed" || status === "resolved"
  );
}

function StatusNotice({
  kind,
  children,
}: {
  kind: "success" | "error";
  children: React.ReactNode;
}) {
  const success = kind === "success";
  const Icon = success ? CheckCircle2 : AlertCircle;
  return (
    <div
      aria-live={success ? "polite" : "assertive"}
      className={`flex items-start gap-2 rounded-lg border px-4 py-3 text-sm ${
        success
          ? "border-emerald-200 bg-emerald-50 text-emerald-900"
          : "border-rose-200 bg-rose-50 text-rose-900"
      }`}
      role={success ? "status" : "alert"}
    >
      <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      {children}
    </div>
  );
}

function FindingRow({
  finding,
  onSelect,
}: {
  finding: Finding;
  onSelect: () => void;
}) {
  const amount = findingAmount(finding);
  return (
    <li>
      <button
        className="grid w-full gap-3 px-4 py-4 text-left transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-ring sm:px-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(150px,0.8fr)_minmax(150px,0.8fr)_auto] lg:items-center"
        onClick={onSelect}
        type="button"
      >
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-foreground">
            {finding.title}
          </span>
          <span className="mt-1 line-clamp-2 block text-xs text-muted-foreground">
            {finding.description}
          </span>
          <span className="mt-1.5 block truncate text-[11px] text-muted-foreground">
            {findingReferences(finding)}
          </span>
        </span>
        <span className="flex flex-wrap items-center gap-2">
          <StatusBadge status={formatStatus(finding.finding_type)} />
          <StatusBadge status={finding.severity} />
        </span>
        <span className="text-xs text-muted-foreground">
          <span className="block font-medium text-foreground">
            {amount ?? "Amount not provided"}
          </span>
          <span className="mt-1 block">
            {formatDate(finding.created_at)}
          </span>
        </span>
        <span className="flex items-center justify-between gap-2 lg:justify-end">
          <StatusBadge status={formatStatus(finding.status)} />
          <ChevronRight
            aria-hidden="true"
            className="size-4 text-muted-foreground"
          />
        </span>
      </button>
    </li>
  );
}

function valueWithCurrency(value: string, currency: string | null) {
  if (
    currency &&
    /^[A-Z]{3}$/.test(currency) &&
    /^-?\d+(?:\.\d{1,2})?$/.test(value)
  ) {
    return formatCurrencyAmount(value, currency);
  }
  return value;
}

function EvidenceCard({
  evidence,
  currency,
}: {
  evidence: FindingEvidence;
  currency: string | null;
}) {
  const sourceRecords = [
    ["Document", evidence.document_id],
    ["Source document", evidence.source_document_id],
    ["Invoice", evidence.invoice_id],
    ["Bank transaction", evidence.bank_transaction_id],
    ["Allocation", evidence.payment_allocation_id],
    ["Extraction", evidence.document_extraction_id ?? evidence.source_extraction_id],
    ["Reconciliation candidate", evidence.reconciliation_candidate_id],
    ["Reconciliation run", evidence.reconciliation_run_id],
    ["Detection run", evidence.anomaly_detection_run_id],
  ].filter((record): record is [string, string] => record[1] !== null);

  return (
    <article className="rounded-lg border border-border/70 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm font-semibold">
            {formatStatus(evidence.evidence_type)}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            {evidence.description}
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] text-slate-700">
          {formatStatus(evidence.source_type)}
        </span>
      </div>

      <dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-muted-foreground">Source record</dt>
          <dd className="mt-0.5 break-all font-mono">
            {evidence.source_entity_type} · {evidence.source_entity_id}
          </dd>
        </div>
        {sourceRecords.map(([label, id]) => (
          <div key={`${label}-${id}`}>
            <dt className="text-muted-foreground">{label} ID</dt>
            <dd className="mt-0.5 break-all font-mono">{id}</dd>
          </div>
        ))}
        {evidence.source_field ? (
          <div>
            <dt className="text-muted-foreground">Source field</dt>
            <dd className="mt-0.5 break-all font-mono">{evidence.source_field}</dd>
          </div>
        ) : null}
        {evidence.page_number !== null ? (
          <div>
            <dt className="text-muted-foreground">PDF page</dt>
            <dd className="mt-0.5">Page {evidence.page_number}</dd>
          </div>
        ) : null}
        {evidence.source_row_number !== null ? (
          <div>
            <dt className="text-muted-foreground">CSV row</dt>
            <dd className="mt-0.5">Row {evidence.source_row_number}</dd>
          </div>
        ) : null}
        {evidence.source_extraction_version !== null ? (
          <div>
            <dt className="text-muted-foreground">Extraction version</dt>
            <dd className="mt-0.5">{evidence.source_extraction_version}</dd>
          </div>
        ) : null}
        {evidence.source_document_hash ? (
          <div className="sm:col-span-2">
            <dt className="text-muted-foreground">Source document SHA-256</dt>
            <dd className="mt-0.5 break-all font-mono">
              {evidence.source_document_hash}
            </dd>
          </div>
        ) : null}
      </dl>

      {evidence.quoted_text ? (
        <blockquote className="mt-3 border-l-2 border-emerald-300 pl-3 text-sm text-slate-700">
          {evidence.quoted_text}
        </blockquote>
      ) : null}

      {evidence.expected_value !== null || evidence.observed_value !== null ? (
        <dl className="mt-3 grid gap-2 sm:grid-cols-2">
          {evidence.expected_value !== null ? (
            <div className="rounded-md bg-slate-50 p-2.5">
              <dt className="text-[11px] text-muted-foreground">
                Expected value
              </dt>
              <dd className="mt-1 break-words text-sm font-medium tabular-nums">
                {valueWithCurrency(evidence.expected_value, currency)}
              </dd>
            </div>
          ) : null}
          {evidence.observed_value !== null ? (
            <div className="rounded-md bg-slate-50 p-2.5">
              <dt className="text-[11px] text-muted-foreground">
                Observed value
              </dt>
              <dd className="mt-1 break-words text-sm font-medium tabular-nums">
                {valueWithCurrency(evidence.observed_value, currency)}
              </dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {evidence.structured_data ? (
        <details className="mt-3">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
            Structured evidence details
          </summary>
          <pre className="mt-2 overflow-x-auto rounded-md bg-slate-50 p-3 text-[11px] leading-relaxed">
            {JSON.stringify(evidence.structured_data, null, 2)}
          </pre>
        </details>
      ) : null}
    </article>
  );
}

export default function AnomaliesPage() {
  const [findingType, setFindingType] = useState<FindingType | "">("");
  const [severity, setSeverity] = useState<FindingSeverity | "">("");
  const [status, setStatus] = useState<FindingStatus | "">("");
  const [page, setPage] = useState(0);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(
    null,
  );
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null);
  const [evidence, setEvidence] = useState<FindingEvidence[]>([]);
  const [evidenceTotal, setEvidenceTotal] = useState(0);
  const [detailRecords, setDetailRecords] = useState<DetailRecords>({
    invoice: null,
    transaction: null,
    unavailable: [],
  });
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [evidenceLoadingMore, setEvidenceLoadingMore] = useState(false);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reviewMessage, setReviewMessage] = useState<string | null>(null);
  const [reviewTarget, setReviewTarget] = useState<FindingStatus | null>(null);
  const [reviewer, setReviewer] = useState("operator");
  const [reviewNote, setReviewNote] = useState("");
  const [latestRun, setLatestRun] = useState<AnomalyDetectionRun | null>(null);
  const [runsLoading, setRunsLoading] = useState(true);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [isDetecting, setIsDetecting] = useState(false);
  const [detectMessage, setDetectMessage] = useState<string | null>(null);
  const [detectError, setDetectError] = useState<string | null>(null);
  const detectInFlightRef = useRef(false);
  const initialRunsLoadedRef = useRef(false);
  const lastListRequestRef = useRef<string | null>(null);

  const queryKey = `${findingType}|${severity}|${status}|${page}`;
  const loadDetectionRuns = useCallback(async () => {
    setRunsLoading(true);
    setRunsError(null);
    try {
      const response = await getAnomalyDetectionRuns({ limit: 5, offset: 0 });
      setLatestRun(response.items[0] ?? null);
    } catch (error) {
      setRunsError(requestError(error));
    } finally {
      setRunsLoading(false);
    }
  }, []);

  const loadFindings = useCallback(
    async (pageOverride?: number) => {
      const targetPage = pageOverride ?? page;
      lastListRequestRef.current = `${findingType}|${severity}|${status}|${targetPage}`;
      setIsLoading(true);
      setListError(null);
      try {
        const response = await getFindings({
          limit: PAGE_SIZE,
          offset: targetPage * PAGE_SIZE,
          ...(findingType ? { findingType } : {}),
          ...(severity ? { severity } : {}),
          ...(status ? { status } : {}),
        });
        setFindings(response.items);
        setTotal(response.total);
      } catch (error) {
        setListError(requestError(error));
      } finally {
        setIsLoading(false);
      }
    },
    [findingType, page, severity, status],
  );

  useEffect(() => {
    if (initialRunsLoadedRef.current) return;
    initialRunsLoadedRef.current = true;
    void loadDetectionRuns();
  }, [loadDetectionRuns]);

  useEffect(() => {
    if (lastListRequestRef.current === queryKey) return;
    lastListRequestRef.current = queryKey;
    void loadFindings();
  }, [loadFindings, queryKey]);

  async function triggerAnomalyDetection() {
    if (
      detectInFlightRef.current ||
      isDetecting ||
      latestRun?.status === "running"
    ) {
      return;
    }
    detectInFlightRef.current = true;
    setIsDetecting(true);
    setDetectError(null);
    setDetectMessage(null);
    try {
      const run = await runAnomalyDetection();
      setLatestRun(run);
      const count = run.summary.finding_count ?? 0;
      setDetectMessage(
        `Anomaly detection run ${run.id.slice(0, 8)} finished (${formatStatus(run.status)}): ${count.toLocaleString()} ${count === 1 ? "finding" : "findings"} evaluated.`,
      );
      setPage(0);
      await Promise.all([loadFindings(0), loadDetectionRuns()]);
    } catch (error) {
      setDetectError(requestError(error));
    } finally {
      detectInFlightRef.current = false;
      setIsDetecting(false);
    }
  }

  async function loadFindingDetail(findingId: string) {
    setSelectedFindingId(findingId);
    setSelectedFinding(null);
    setEvidence([]);
    setEvidenceTotal(0);
    setEvidenceError(null);
    setDetailRecords({ invoice: null, transaction: null, unavailable: [] });
    setDetailError(null);
    setReviewError(null);
    setReviewMessage(null);
    setReviewTarget(null);
    setDetailLoading(true);
    try {
      const [findingResult, evidenceResult] = await Promise.allSettled([
        getFinding(findingId),
        getFindingEvidence({ findingId, limit: PAGE_SIZE, offset: 0 }),
      ]);
      if (findingResult.status === "rejected") {
        throw findingResult.reason;
      }
      const finding = findingResult.value;
      const evidencePage =
        evidenceResult.status === "fulfilled" ? evidenceResult.value : null;
      const invoiceRequest: Promise<Invoice | null> = finding.invoice_id
        ? getInvoice(finding.invoice_id)
        : Promise.resolve(null);
      const transactionRequest: Promise<BankTransaction | null> =
        finding.bank_transaction_id
          ? getBankTransaction(finding.bank_transaction_id)
          : Promise.resolve(null);
      const [invoiceResult, transactionResult] = await Promise.allSettled([
        invoiceRequest,
        transactionRequest,
      ]);

      const unavailable: string[] = [];
      let invoice: Invoice | null = null;
      let transaction: BankTransaction | null = null;
      if (invoiceResult.status === "fulfilled") {
        invoice = invoiceResult.value;
      } else {
        unavailable.push("linked invoice");
      }
      if (transactionResult.status === "fulfilled") {
        transaction = transactionResult.value;
      } else {
        unavailable.push("linked bank transaction");
      }
      setSelectedFinding(finding);
      setEvidence(evidencePage?.items ?? []);
      setEvidenceTotal(evidencePage?.total ?? 0);
      setEvidenceError(
        evidenceResult.status === "rejected"
          ? requestError(evidenceResult.reason)
          : null,
      );
      setDetailRecords({ invoice, transaction, unavailable });
    } catch (error) {
      setDetailError(requestError(error));
    } finally {
      setDetailLoading(false);
    }
  }

  async function loadMoreEvidence() {
    if (!selectedFindingId) return;
    setEvidenceLoadingMore(true);
    setEvidenceError(null);
    try {
      const pageResponse = await getFindingEvidence({
        findingId: selectedFindingId,
        limit: PAGE_SIZE,
        offset: evidenceTotal === 0 ? 0 : evidence.length,
      });
      setEvidence((current) => [...current, ...pageResponse.items]);
      setEvidenceTotal(pageResponse.total);
    } catch (error) {
      setEvidenceError(requestError(error));
    } finally {
      setEvidenceLoadingMore(false);
    }
  }

  async function submitReview(target: FindingStatus) {
    if (!selectedFinding) return;
    setReviewBusy(true);
    setReviewError(null);
    setReviewMessage(null);
    try {
      const updated = await updateFindingStatus(selectedFinding.id, {
        status: target,
        reviewer: reviewer.trim() || "operator",
        ...(reviewNote.trim() ? { note: reviewNote.trim() } : {}),
      });
      setSelectedFinding(updated);
      setReviewTarget(null);
      setReviewNote("");
      setReviewMessage(
        `Finding status updated to ${formatStatus(updated.status)}. This records a review decision; it is not a fraud determination.`,
      );
      await loadFindings();
    } catch (error) {
      const message = requestError(error);
      setReviewTarget(null);
      await loadFindingDetail(selectedFinding.id);
      setReviewError(message);
    } finally {
      setReviewBusy(false);
    }
  }

  const hasFilters = Boolean(findingType || severity || status);
  const detectionActive = isDetecting || latestRun?.status === "running";

  return (
    <DashboardShell>
      <PageHeading
        description="Review evidence-backed potential discrepancies. Findings are rule-generated candidates for human review, not confirmed fraud."
        title="Anomalies"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selectedFindingId ? (
              <Button
                onClick={() => {
                  setSelectedFindingId(null);
                  setSelectedFinding(null);
                  setDetailError(null);
                }}
                variant="outline"
              >
                <ArrowLeft aria-hidden="true" />
                All findings
              </Button>
            ) : null}
            <RunAnomalyDetectionButton
              isRunning={detectionActive}
              onRun={() => void triggerAnomalyDetection()}
            />
          </div>
        }
      />

      {!selectedFindingId ? (
        <div className="space-y-5">
          {detectMessage ? (
            <StatusNotice kind="success">{detectMessage}</StatusNotice>
          ) : null}
          {detectError ? (
            <StatusNotice kind="error">{detectError}</StatusNotice>
          ) : null}

          <AnomalyDetectionRunCard
            error={runsError}
            isLoading={runsLoading}
            isRunning={detectionActive}
            latestRun={latestRun}
            onRetry={() => void loadDetectionRuns()}
          />

          <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm text-amber-950">
            <ShieldAlert
              aria-hidden="true"
              className="mt-0.5 size-5 shrink-0"
            />
            <p>
              A finding signals a possible discrepancy to investigate. It does
              not establish fraud or wrongdoing. Use the source evidence and
              make review decisions against the underlying records.
            </p>
          </div>

          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
                <div>
                  <CardTitle className="text-[15px]">Findings</CardTitle>
                  <CardDescription className="mt-1">
                    Global findings across detection runs ·{" "}
                    {isLoading ? "Loading…" : `${total.toLocaleString()} results`}
                  </CardDescription>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  <label className="text-xs font-medium text-muted-foreground">
                    Category
                    <select
                      className="mt-1 block h-9 min-w-48 rounded-md border border-input bg-white px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onChange={(event) => {
                        setPage(0);
                        setFindingType(event.target.value as FindingType | "");
                      }}
                      value={findingType}
                    >
                      <option value="">All categories</option>
                      {FINDING_TYPES.map((item) => (
                        <option key={item.value} value={item.value}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-medium text-muted-foreground">
                    Severity
                    <select
                      className="mt-1 block h-9 min-w-32 rounded-md border border-input bg-white px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onChange={(event) => {
                        setPage(0);
                        setSeverity(event.target.value as FindingSeverity | "");
                      }}
                      value={severity}
                    >
                      <option value="">All severities</option>
                      {SEVERITIES.map((item) => (
                        <option key={item} value={item}>
                          {formatStatus(item)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs font-medium text-muted-foreground">
                    Review status
                    <select
                      className="mt-1 block h-9 min-w-36 rounded-md border border-input bg-white px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onChange={(event) => {
                        setPage(0);
                        setStatus(event.target.value as FindingStatus | "");
                      }}
                      value={status}
                    >
                      <option value="">All statuses</option>
                      {STATUSES.map((item) => (
                        <option key={item} value={item}>
                          {formatStatus(item)}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-0">
              {listError ? (
                <div className="p-5 sm:p-6">
                  <StatusNotice kind="error">{listError}</StatusNotice>
                  <Button
                    className="mt-3"
                    onClick={() => void loadFindings()}
                    variant="outline"
                  >
                    <RefreshCw aria-hidden="true" />
                    Retry
                  </Button>
                </div>
              ) : isLoading ? (
                <div
                  aria-label="Loading findings"
                  aria-live="polite"
                  className="space-y-3 p-5"
                  role="status"
                >
                  <span className="sr-only">Loading findings</span>
                  {[0, 1, 2].map((row) => (
                    <div className="h-24 animate-pulse rounded-lg bg-muted" key={row} />
                  ))}
                </div>
              ) : findings.length === 0 ? (
                <div className="p-5 sm:p-6">
                  <EmptyState
                    description={
                      hasFilters
                        ? "No findings match the selected filters. Adjust or clear the filters to see other results."
                        : "No findings have been returned by the detection service."
                    }
                    icon={FileSearch}
                    title={hasFilters ? "No matching findings" : "No findings yet"}
                  />
                  {hasFilters ? (
                    <div className="mt-4 text-center">
                      <Button
                        onClick={() => {
                          setFindingType("");
                          setSeverity("");
                          setStatus("");
                          setPage(0);
                        }}
                        variant="outline"
                      >
                        Clear filters
                      </Button>
                    </div>
                  ) : null}
                </div>
              ) : (
                <>
                  <ul className="divide-y divide-border/60">
                    {findings.map((finding) => (
                      <FindingRow
                        finding={finding}
                        key={finding.id}
                        onSelect={() => void loadFindingDetail(finding.id)}
                      />
                    ))}
                  </ul>
                  <div className="flex flex-col gap-3 border-t border-border/60 px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                    <p className="text-xs text-muted-foreground">
                      Showing {page * PAGE_SIZE + 1}–
                      {Math.min((page + 1) * PAGE_SIZE, total)} of{" "}
                      {total.toLocaleString()} findings
                    </p>
                    <div className="flex gap-2">
                      <Button
                        disabled={page === 0 || isLoading}
                        onClick={() => setPage((current) => current - 1)}
                        size="sm"
                        variant="outline"
                      >
                        <ChevronLeft aria-hidden="true" />
                        Previous
                      </Button>
                      <Button
                        disabled={(page + 1) * PAGE_SIZE >= total || isLoading}
                        onClick={() => setPage((current) => current + 1)}
                        size="sm"
                        variant="outline"
                      >
                        Next
                        <ChevronRight aria-hidden="true" />
                      </Button>
                    </div>
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      ) : detailLoading ? (
        <div
          aria-label="Loading finding details"
          aria-live="polite"
          className="h-80 animate-pulse rounded-xl bg-muted"
          role="status"
        >
          <span className="sr-only">Loading finding details</span>
        </div>
      ) : detailError ? (
        <div className="space-y-3">
          <StatusNotice kind="error">{detailError}</StatusNotice>
          <Button
            onClick={() => void loadFindingDetail(selectedFindingId)}
            variant="outline"
          >
            <RefreshCw aria-hidden="true" />
            Retry
          </Button>
        </div>
      ) : selectedFinding ? (
        <div className="space-y-5">
          {reviewMessage ? <StatusNotice kind="success">{reviewMessage}</StatusNotice> : null}
          {reviewError ? <StatusNotice kind="error">{reviewError}</StatusNotice> : null}

          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="px-5 pt-5 pb-3 sm:px-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap gap-2">
                    <StatusBadge status={selectedFinding.severity} />
                    <StatusBadge status={formatStatus(selectedFinding.status)} />
                    <StatusBadge
                      status={formatStatus(selectedFinding.finding_type)}
                    />
                  </div>
                  <CardTitle className="mt-3 text-lg">
                    {selectedFinding.title}
                  </CardTitle>
                  <CardDescription className="mt-1.5 max-w-3xl">
                    {selectedFinding.description}
                  </CardDescription>
                </div>
                <div className="text-right text-xs text-muted-foreground">
                  <p>Created {formatDate(selectedFinding.created_at)}</p>
                  <p className="mt-1">
                    Rule {selectedFinding.rule_id} · version{" "}
                    {selectedFinding.rule_version}
                  </p>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-4 px-5 pb-5 sm:px-6">
              <div className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50/70 p-3 text-xs leading-relaxed text-sky-950">
                <CircleHelp
                  aria-hidden="true"
                  className="mt-0.5 size-4 shrink-0"
                />
                This finding was produced by a deterministic detection rule. It
                is a review candidate, not an AI-generated conclusion or a
                determination of fraud.
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-border/70 bg-white p-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Canonical references
                  </p>
                  <dl className="mt-2 space-y-2 text-xs">
                    {selectedFinding.vendor_id ? (
                      <div>
                        <dt className="text-muted-foreground">Vendor ID</dt>
                        <dd className="mt-0.5 break-all font-mono">
                          {detailRecords.invoice?.vendor.id ===
                          selectedFinding.vendor_id
                            ? `${detailRecords.invoice.vendor.display_name} · `
                            : ""}
                          {selectedFinding.vendor_id}
                        </dd>
                      </div>
                    ) : null}
                    {selectedFinding.invoice_id ? (
                      <div>
                        <dt className="text-muted-foreground">Invoice</dt>
                        <dd className="mt-0.5 break-all font-mono">
                          {detailRecords.invoice
                            ? `${detailRecords.invoice.invoice_number} · `
                            : ""}
                          {selectedFinding.invoice_id}
                        </dd>
                        {detailRecords.invoice ? (
                          <dd className="mt-1 font-sans font-medium tabular-nums">
                            {formatCurrencyAmount(
                              detailRecords.invoice.total_amount,
                              detailRecords.invoice.currency,
                            )}
                          </dd>
                        ) : null}
                      </div>
                    ) : null}
                    {selectedFinding.bank_transaction_id ? (
                      <div>
                        <dt className="text-muted-foreground">
                          Bank transaction
                        </dt>
                        <dd className="mt-0.5 break-all font-mono">
                          {selectedFinding.bank_transaction_id}
                        </dd>
                        {detailRecords.transaction ? (
                          <dd className="mt-1 font-sans font-medium tabular-nums">
                            {detailRecords.transaction.reference_number
                              ? `${detailRecords.transaction.reference_number} · `
                              : ""}
                            {formatCurrencyAmount(
                              detailRecords.transaction.amount,
                              detailRecords.transaction.currency,
                            )}
                            {" · "}
                            {detailRecords.transaction.direction}
                          </dd>
                        ) : null}
                      </div>
                    ) : null}
                    {selectedFinding.reconciliation_run_id ? (
                      <div>
                        <dt className="text-muted-foreground">
                          Reconciliation run
                        </dt>
                        <dd className="mt-0.5 break-all font-mono">
                          {selectedFinding.reconciliation_run_id}
                        </dd>
                      </div>
                    ) : null}
                    <div>
                      <dt className="text-muted-foreground">
                        Detection run
                      </dt>
                      <dd className="mt-0.5 break-all font-mono">
                        {selectedFinding.detection_run_id}
                      </dd>
                    </div>
                  </dl>
                  {detailRecords.unavailable.length ? (
                    <p className="mt-2 text-xs text-amber-800">
                      Could not load {detailRecords.unavailable.join(" and ")}{" "}
                      details. The finding still shows its stored canonical IDs
                      and evidence.
                    </p>
                  ) : null}
                </div>

                <div className="rounded-lg border border-border/70 bg-white p-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Rule evidence summary
                  </p>
                  {Object.keys(selectedFinding.evidence_summary).length ? (
                    <dl className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                      {Object.entries(selectedFinding.evidence_summary).map(
                        ([key, value]) => (
                          <div className="min-w-0" key={key}>
                            <dt className="text-muted-foreground">
                              {formatStatus(key)}
                            </dt>
                            <dd className="mt-0.5 break-words font-medium">
                              {typeof value === "string" ||
                              typeof value === "number" ||
                              typeof value === "boolean"
                                ? String(value)
                                : JSON.stringify(value)}
                            </dd>
                          </div>
                        ),
                      )}
                    </dl>
                  ) : (
                    <p className="mt-2 text-xs text-muted-foreground">
                      No summary values were returned for this finding.
                    </p>
                  )}
                </div>
              </div>

              <div className="rounded-lg border border-border/70 bg-white p-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Review decision
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Confirming means you confirmed the discrepancy for review; it
                  does not mean fraud is established.
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {ALLOWED_TRANSITIONS[selectedFinding.status].map((target) => (
                    <Button
                      disabled={reviewBusy}
                      key={target}
                      onClick={() => {
                        setReviewError(null);
                        setReviewMessage(null);
                        setReviewNote("");
                        if (isConfirmationRequired(target)) {
                          setReviewTarget(target);
                        } else {
                          void submitReview(target);
                        }
                      }}
                      size="sm"
                      variant={
                        target === "dismissed"
                          ? "outline"
                          : target === "confirmed"
                            ? "secondary"
                            : "outline"
                      }
                    >
                      {REVIEW_ACTION_LABELS[target]}
                    </Button>
                  ))}
                </div>
                {reviewTarget ? (
                  <div
                    aria-label="Confirm review status change"
                    className="mt-4 rounded-lg border border-amber-200 bg-amber-50/70 p-4"
                  >
                    <p className="text-sm font-semibold">
                      Confirm “{REVIEW_ACTION_LABELS[reviewTarget]}”?
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      This change is stored with a reviewer and optional note
                      in the audit history.
                    </p>
                    <div className="mt-3 grid gap-3 sm:grid-cols-2">
                      <label className="text-xs font-medium">
                        Reviewer
                        <input
                          className="mt-1 block h-9 w-full rounded-md border border-input bg-white px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          maxLength={100}
                          onChange={(event) => setReviewer(event.target.value)}
                          value={reviewer}
                        />
                      </label>
                      <label className="text-xs font-medium">
                        Review note (optional)
                        <input
                          className="mt-1 block h-9 w-full rounded-md border border-input bg-white px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          maxLength={1000}
                          onChange={(event) => setReviewNote(event.target.value)}
                          value={reviewNote}
                        />
                      </label>
                    </div>
                    <div className="mt-3 flex gap-2">
                      <Button
                        disabled={reviewBusy || !reviewer.trim()}
                        onClick={() => void submitReview(reviewTarget)}
                        size="sm"
                      >
                        {reviewBusy ? (
                          <LoaderCircle
                            aria-hidden="true"
                            className="animate-spin"
                          />
                        ) : null}
                        Confirm status change
                      </Button>
                      <Button
                        disabled={reviewBusy}
                        onClick={() => setReviewTarget(null)}
                        size="sm"
                        variant="outline"
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            </CardContent>
          </Card>

          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
              <CardTitle className="text-[15px]">Source evidence</CardTitle>
              <CardDescription className="mt-1">
                {evidenceTotal.toLocaleString()} stored evidence records. Source
                citations are shown only when supplied by the backend.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 p-5 sm:p-6">
              {evidence.length ? (
                evidence.map((item) => (
                  <EvidenceCard
                    currency={
                      typeof selectedFinding.evidence_summary.currency === "string"
                        ? selectedFinding.evidence_summary.currency
                        : null
                    }
                    evidence={item}
                    key={item.id}
                  />
                ))
              ) : (
                <EmptyState
                  description="The evidence endpoint returned no records for this finding. The rule summary alone may not fully verify its claims."
                  icon={FileSearch}
                  title="No source evidence available"
                />
              )}
              {evidenceError ? (
                <div className="space-y-2">
                  <StatusNotice kind="error">{evidenceError}</StatusNotice>
                  <Button
                    onClick={() => void loadMoreEvidence()}
                    variant="outline"
                  >
                    <RefreshCw aria-hidden="true" />
                    Retry evidence
                  </Button>
                </div>
              ) : null}
              {evidence.length < evidenceTotal ? (
                <div className="flex justify-center pt-1">
                  <Button
                    disabled={evidenceLoadingMore}
                    onClick={() => void loadMoreEvidence()}
                    variant="outline"
                  >
                    {evidenceLoadingMore ? (
                      <LoaderCircle
                        aria-hidden="true"
                        className="animate-spin"
                      />
                    ) : (
                      <ChevronRight aria-hidden="true" />
                    )}
                    {evidenceLoadingMore
                      ? "Loading evidence…"
                      : "Load more evidence"}
                  </Button>
                </div>
              ) : null}
            </CardContent>
          </Card>

          {selectedFinding.status_events.length ||
          selectedFinding.occurrences.length ? (
            <Card className="rounded-xl border-border/80 py-0 shadow-xs">
              <CardHeader className="px-5 pt-5 pb-2 sm:px-6">
                <CardTitle className="text-[15px]">
                  Review and detection history
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4 p-5 pt-2 sm:px-6">
                {selectedFinding.status_events.length ? (
                  <section aria-label="Review status history">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Status decisions
                    </h3>
                    <ol className="mt-2 space-y-2">
                      {selectedFinding.status_events.map((event) => (
                        <li
                          className="border-l-2 border-slate-200 pl-3 text-xs"
                          key={event.id}
                        >
                          <p>
                            {formatStatus(event.from_status)} →{" "}
                            {formatStatus(event.to_status)} by {event.reviewer}
                            {" · "}
                            {formatDate(event.changed_at)}
                          </p>
                          {event.note ? (
                            <p className="mt-0.5 text-muted-foreground">
                              {event.note}
                            </p>
                          ) : null}
                        </li>
                      ))}
                    </ol>
                  </section>
                ) : null}
                {selectedFinding.occurrences.length ? (
                  <section aria-label="Detection occurrences">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Detection occurrences
                    </h3>
                    <ul className="mt-2 space-y-2">
                      {selectedFinding.occurrences.map((occurrence) => (
                        <li
                          className="text-xs text-muted-foreground"
                          key={occurrence.id}
                        >
                          Detection run {occurrence.detection_run_id} ·{" "}
                          {formatDate(occurrence.observed_at)}
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : null}
              </CardContent>
            </Card>
          ) : null}
        </div>
      ) : null}
    </DashboardShell>
  );
}
