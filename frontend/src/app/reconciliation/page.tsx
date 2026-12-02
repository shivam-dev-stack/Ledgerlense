"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  LoaderCircle,
  RefreshCw,
  Scale,
  SearchCheck,
  X,
} from "lucide-react";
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
  getBankTransaction,
  getInvoice,
  getInvoicePayments,
  getReconciliationCandidates,
  getReconciliationRun,
  getReconciliationRuns,
  getTransactionAllocationStatus,
  reviewReconciliationCandidate,
  startReconciliation,
  type BankTransaction,
  type CandidateReviewRequest,
  type Invoice,
  type InvoicePayment,
  type ReconciliationCandidate,
  type ReconciliationRun,
  type TransactionAllocationStatus,
} from "@/lib/api-client";

const RUN_PAGE_SIZE = 20;
const CANDIDATE_PAGE_SIZE = 20;

type CandidateDetails = {
  candidate: ReconciliationCandidate;
  invoice: Invoice | null;
  transaction: BankTransaction;
  invoicePayments: InvoicePayment | null;
  transactionStatus: TransactionAllocationStatus;
};

function formatDate(value: string) {
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = dateOnly
    ? new Date(
        Number(value.slice(0, 4)),
        Number(value.slice(5, 7)) - 1,
        Number(value.slice(8, 10)),
      )
    : new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        ...(dateOnly ? {} : { timeStyle: "short" as const }),
      }).format(date);
}

function formatStatus(status: string) {
  return status
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function formatMoney(value: string, currency: string) {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value);
  if (!match || (match[3]?.length ?? 0) > 2) return `${value} ${currency}`;

  const [, sign, whole, rawFraction = ""] = match;
  const cents = rawFraction.padEnd(2, "0");
  const amount = BigInt(`${sign}${whole}`);
  const formatter = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  });
  const parts = formatter.formatToParts(amount);
  const lastIntegerIndex = parts.findLastIndex((part) => part.type === "integer");
  const decimal =
    new Intl.NumberFormat(undefined)
      .formatToParts(1.1)
      .find((part) => part.type === "decimal")?.value ?? ".";

  return parts
    .map(
      (part, index) =>
        part.value +
        (index === lastIntegerIndex ? `${decimal}${cents}` : ""),
    )
    .join("");
}

function summaryCount(run: ReconciliationRun, key: string) {
  const value = run.summary[key];
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : "Unavailable";
}

function isPositiveMoney(value: string) {
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!match || match[1].length > 16) return false;
  return (
    BigInt(match[1]) * BigInt(100) +
    BigInt((match[2] ?? "").padEnd(2, "0")) >
    BigInt(0)
  );
}

function getErrorMessage(error: unknown) {
  return error instanceof Error
    ? error.message
    : "The reconciliation request could not be completed.";
}

function RunFailure({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <div
      aria-live="polite"
      className="flex flex-col gap-3 rounded-xl border border-rose-200 bg-rose-50 p-5 sm:flex-row sm:items-center sm:justify-between"
      role="alert"
    >
      <div className="flex items-start gap-3">
        <AlertCircle
          aria-hidden="true"
          className="mt-0.5 size-5 shrink-0 text-rose-700"
        />
        <div>
          <p className="text-sm font-semibold text-rose-900">
            Reconciliation data unavailable
          </p>
          <p className="mt-1 text-sm text-rose-800">{message}</p>
        </div>
      </div>
      <Button className="shrink-0" onClick={onRetry} variant="outline">
        <RefreshCw aria-hidden="true" />
        Retry
      </Button>
    </div>
  );
}

function RunSummary({ run }: { run: ReconciliationRun }) {
  const metrics = [
    ["Candidates", "candidate_count"],
    ["Automatic allocations", "automatic_allocation_count"],
    ["Fully allocated transactions", "fully_allocated_transactions"],
    ["Partially allocated transactions", "partially_allocated_transactions"],
    ["Unallocated transactions", "unallocated_transactions"],
    ["Require review", "requires_review_transactions"],
  ] as const;

  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {metrics.map(([label, key]) => (
        <div className="rounded-lg border border-border/70 bg-white p-4" key={key}>
          <p className="text-xs text-muted-foreground">{label}</p>
          <p className="mt-1 text-xl font-semibold tabular-nums">
            {summaryCount(run, key)}
          </p>
        </div>
      ))}
    </div>
  );
}

function ReviewActions({
  candidate,
  busy,
  onReview,
}: {
  candidate: ReconciliationCandidate;
  busy: boolean;
  onReview: (request: CandidateReviewRequest) => Promise<void>;
}) {
  const [amount, setAmount] = useState(candidate.proposed_amount ?? "");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const canApprove =
    candidate.invoice_id !== null && isPositiveMoney(amount) && !busy;

  async function submit(action: CandidateReviewRequest["action"]) {
    setError(null);
    if (action === "approve" && !canApprove) {
      setError(
        candidate.invoice_id
          ? "Enter a positive amount with no more than two decimal places."
          : "This candidate has no invoice to allocate against.",
      );
      return;
    }

    try {
      await onReview({
        action,
        ...(action === "approve" ? { allocated_amount: amount.trim() } : {}),
        reviewer: "operator",
        ...(notes.trim() ? { notes: notes.trim() } : {}),
      });
    } catch (reviewError) {
      setError(getErrorMessage(reviewError));
    }
  }

  if (candidate.status !== "pending") {
    return (
      <div className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-muted-foreground">
        This candidate has already been reviewed. Review decisions are
        retained in the event history below.
      </div>
    );
  }

  return (
    <div className="mt-4 rounded-lg border border-border/70 bg-slate-50/70 p-3">
      {candidate.invoice_id ? (
        <label className="block max-w-xs text-xs font-medium text-foreground">
          Allocation amount ({candidate.currency})
          <input
            aria-label={`Allocation amount for candidate ${candidate.id}`}
            className="mt-1.5 h-9 w-full rounded-md border border-input bg-white px-3 text-sm tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring"
            inputMode="decimal"
            onChange={(event) => setAmount(event.target.value)}
            value={amount}
          />
          {candidate.proposed_amount ? (
            <span className="mt-1 block font-normal text-muted-foreground">
              Suggested: {formatMoney(candidate.proposed_amount, candidate.currency)}
            </span>
          ) : null}
        </label>
      ) : (
        <p className="text-xs text-muted-foreground">
          This transaction has no invoice match to approve.
        </p>
      )}
      <label className="mt-3 block max-w-xl text-xs font-medium text-foreground">
        Review note (optional)
        <input
          className="mt-1.5 h-9 w-full rounded-md border border-input bg-white px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
          maxLength={1000}
          onChange={(event) => setNotes(event.target.value)}
          placeholder="Add context to the audit record"
          value={notes}
        />
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        {candidate.invoice_id ? (
          <Button
            disabled={!canApprove}
            onClick={() => void submit("approve")}
            size="sm"
          >
            {busy ? (
              <LoaderCircle aria-hidden="true" className="animate-spin" />
            ) : (
              <Check aria-hidden="true" />
            )}
            Approve allocation
          </Button>
        ) : null}
        <Button
          disabled={busy}
          onClick={() => void submit("reject")}
          size="sm"
          variant="outline"
        >
          <X aria-hidden="true" />
          Reject
        </Button>
        <Button
          disabled={busy}
          onClick={() => void submit("leave_unmatched")}
          size="sm"
          variant="ghost"
        >
          Leave unmatched
        </Button>
      </div>
      {error ? (
        <p aria-live="assertive" className="mt-2 text-xs text-rose-700" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function CandidateCard({
  details,
  busy,
  onReview,
}: {
  details: CandidateDetails;
  busy: boolean;
  onReview: (candidateId: string, request: CandidateReviewRequest) => Promise<void>;
}) {
  const { candidate, invoice, transaction, invoicePayments, transactionStatus } =
    details;
  const unmatched = candidate.invoice_id === null;

  return (
    <article
      className={`rounded-xl border p-4 sm:p-5 ${
        unmatched
          ? "border-amber-200 bg-amber-50/30"
          : "border-border/80 bg-white"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">
              {unmatched ? "No invoice match proposed" : "Invoice candidate"}
            </h3>
            <StatusBadge status={formatStatus(candidate.status)} />
          </div>
          <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
            Candidate {candidate.id}
          </p>
        </div>
        <div className="text-right">
          <p className="text-xs text-muted-foreground">Ranking score</p>
          <p className="font-semibold tabular-nums">
            {candidate.matching_score}/100
          </p>
          <p className="text-[11px] text-muted-foreground">not a probability</p>
        </div>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <section
          aria-label="Invoice details"
          className={`rounded-lg border p-3 ${
            unmatched
              ? "border-amber-200/80 bg-amber-50/60"
              : "border-border/60 bg-slate-50/70"
          }`}
        >
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Invoice
          </p>
          {invoice ? (
            <>
              <p className="mt-2 text-sm font-semibold">
                {invoice.vendor.display_name}
              </p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {invoice.invoice_number} · {formatDate(invoice.invoice_date)}
              </p>
              <p className="mt-2 text-sm font-semibold tabular-nums">
                {formatMoney(invoice.total_amount, invoice.currency)}
              </p>
              {invoicePayments ? (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <StatusBadge
                    status={formatStatus(invoicePayments.payment_status)}
                  />
                  <span className="text-xs text-muted-foreground">
                    Current paid:{" "}
                    {formatMoney(
                      invoicePayments.allocated_amount,
                      invoicePayments.currency,
                    )}
                  </span>
                </div>
              ) : null}
              {invoicePayments?.allocations.length ? (
                <ul className="mt-3 space-y-1 border-t border-border/60 pt-2">
                  {invoicePayments.allocations.map((allocation) => (
                    <li
                      className="flex flex-wrap justify-between gap-x-3 text-xs"
                      key={allocation.id}
                    >
                      <span className="text-muted-foreground">
                        {formatStatus(allocation.allocation_type)} allocation ·
                        transaction {allocation.bank_transaction_id.slice(0, 8)}
                      </span>
                      <span className="font-medium tabular-nums">
                        {formatMoney(
                          allocation.allocated_amount,
                          allocation.currency,
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : (
            <p className="mt-2 text-sm text-amber-900">
              No invoice is linked to this candidate. This is not a run-wide
              list of all unmatched invoices.
            </p>
          )}
        </section>

        <section
          aria-label="Bank transaction details"
          className="rounded-lg border border-border/60 bg-slate-50/70 p-3"
        >
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Bank transaction
          </p>
          <p className="mt-2 text-sm font-semibold tabular-nums">
            {formatMoney(transaction.amount, transaction.currency)}{" "}
            <span className="font-normal text-muted-foreground">
              · {formatStatus(transaction.direction)}
            </span>
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {transaction.description || "No description"} ·{" "}
            {formatDate(transaction.transaction_date)}
          </p>
          <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
            Transaction {transaction.id}
            {transaction.reference_number
              ? ` · Ref ${transaction.reference_number}`
              : ""}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <StatusBadge
              status={formatStatus(transactionStatus.allocation_status)}
            />
            <span className="text-xs text-muted-foreground">
              Current remaining:{" "}
              {formatMoney(
                transactionStatus.remaining_amount,
                transactionStatus.currency,
              )}
            </span>
          </div>
        </section>
      </div>

      <div className="mt-4 flex flex-wrap gap-1.5">
        {candidate.matching_reasons.map((reason) => (
          <span
            className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] text-slate-700"
            key={reason}
          >
            {formatStatus(reason)}
          </span>
        ))}
        <span className="rounded-full border border-border px-2.5 py-1 text-[11px] text-muted-foreground">
          Rule: {formatStatus(candidate.matching_rule)}
        </span>
      </div>

      {candidate.ambiguity_warnings.length ? (
        <ul className="mt-3 space-y-1 text-xs text-amber-900">
          {candidate.ambiguity_warnings.map((warning) => (
            <li className="flex gap-2" key={warning}>
              <CircleHelp aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
              {warning}
            </li>
          ))}
        </ul>
      ) : null}

      <ReviewActions
        busy={busy}
        candidate={candidate}
        onReview={(request) => onReview(candidate.id, request)}
      />

      {candidate.review_events.length ? (
        <details className="mt-3 border-t border-border/60 pt-3">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
            Review history ({candidate.review_events.length})
          </summary>
          <ul className="mt-2 space-y-2">
            {candidate.review_events.map((event) => (
              <li className="text-xs" key={event.id}>
                <span className="font-medium">
                  {formatStatus(event.action)}
                </span>{" "}
                by {event.reviewer} · {formatDate(event.created_at)}
                {event.notes ? (
                  <p className="mt-0.5 text-muted-foreground">{event.notes}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  );
}

export default function ReconciliationPage() {
  const [runs, setRuns] = useState<ReconciliationRun[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [runsLoading, setRunsLoading] = useState(true);
  const [runsLoadingMore, setRunsLoadingMore] = useState(false);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<ReconciliationRun | null>(null);
  const [candidates, setCandidates] = useState<CandidateDetails[]>([]);
  const [candidateTotal, setCandidateTotal] = useState(0);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailLoadingMore, setDetailLoadingMore] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const [showStartConfirm, setShowStartConfirm] = useState(false);
  const [dateWindowDays, setDateWindowDays] = useState("30");
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reviewBusyId, setReviewBusyId] = useState<string | null>(null);
  const initialLoadStartedRef = useRef(false);

  const loadRuns = useCallback(async () => {
    setRunsLoading(true);
    setRunsError(null);
    try {
      const page = await getReconciliationRuns({
        limit: RUN_PAGE_SIZE,
        offset: 0,
      });
      setRuns(page.items);
      setRunsTotal(page.total);
    } catch (error) {
      setRunsError(getErrorMessage(error));
    } finally {
      setRunsLoading(false);
    }
  }, []);

  async function loadMoreRuns() {
    setRunsLoadingMore(true);
    setRunsError(null);
    try {
      const page = await getReconciliationRuns({
        limit: RUN_PAGE_SIZE,
        offset: runs.length,
      });
      setRuns((current) => [...current, ...page.items]);
      setRunsTotal(page.total);
    } catch (error) {
      setRunsError(getErrorMessage(error));
    } finally {
      setRunsLoadingMore(false);
    }
  }

  const hydrateCandidates = useCallback(
    async (
      rows: ReconciliationCandidate[],
    ): Promise<CandidateDetails[]> => {
      const invoiceIds = [...new Set(
        rows.flatMap((candidate) =>
          candidate.invoice_id ? [candidate.invoice_id] : [],
        ),
      )];
      const transactionIds = [...new Set(
        rows.map((candidate) => candidate.bank_transaction_id),
      )];

      const [invoices, transactions, payments, statuses] = await Promise.all([
        Promise.all(invoiceIds.map((id) => getInvoice(id))),
        Promise.all(transactionIds.map((id) => getBankTransaction(id))),
        Promise.all(invoiceIds.map((id) => getInvoicePayments(id))),
        Promise.all(transactionIds.map((id) => getTransactionAllocationStatus(id))),
      ]);
      const invoiceById = new Map(invoices.map((item) => [item.id, item]));
      const transactionById = new Map(
        transactions.map((item) => [item.id, item]),
      );
      const paymentByInvoiceId = new Map(
        payments.map((item) => [item.invoice_id, item]),
      );
      const statusByTransactionId = new Map(
        statuses.map((item) => [item.bank_transaction_id, item]),
      );

      return rows.map((candidate) => {
        const transaction = transactionById.get(
          candidate.bank_transaction_id,
        );
        const transactionStatus = statusByTransactionId.get(
          candidate.bank_transaction_id,
        );
        if (!transaction || !transactionStatus) {
          throw new Error(
            "The API did not return the transaction details needed for this candidate.",
          );
        }
        return {
          candidate,
          invoice: candidate.invoice_id
            ? (invoiceById.get(candidate.invoice_id) ?? null)
            : null,
          transaction,
          invoicePayments: candidate.invoice_id
            ? (paymentByInvoiceId.get(candidate.invoice_id) ?? null)
            : null,
          transactionStatus,
        };
      });
    },
    [],
  );

  const loadRunDetail = useCallback(
    async (runId: string) => {
      setSelectedRunId(runId);
      setDetailLoading(true);
      setDetailError(null);
      setActionError(null);
      try {
        const [run, page] = await Promise.all([
          getReconciliationRun(runId),
          getReconciliationCandidates({
            runId,
            limit: CANDIDATE_PAGE_SIZE,
            offset: 0,
          }),
        ]);
        const hydrated = await hydrateCandidates(page.items);
        setSelectedRun(run);
        setCandidates(hydrated);
        setCandidateTotal(page.total);
      } catch (error) {
        setDetailError(getErrorMessage(error));
        setSelectedRun(null);
        setCandidates([]);
        setCandidateTotal(0);
      } finally {
        setDetailLoading(false);
      }
    },
    [hydrateCandidates],
  );

  useEffect(() => {
    if (initialLoadStartedRef.current) return;
    initialLoadStartedRef.current = true;
    void loadRuns();
  }, [loadRuns]);

  async function loadMoreCandidates() {
    if (!selectedRunId) return;
    setDetailLoadingMore(true);
    setDetailError(null);
    try {
      const page = await getReconciliationCandidates({
        runId: selectedRunId,
        limit: CANDIDATE_PAGE_SIZE,
        offset: candidates.length,
      });
      const hydrated = await hydrateCandidates(page.items);
      setCandidates((current) => [...current, ...hydrated]);
      setCandidateTotal(page.total);
    } catch (error) {
      setDetailError(getErrorMessage(error));
    } finally {
      setDetailLoadingMore(false);
    }
  }

  async function confirmStart() {
    const days = Number(dateWindowDays);
    if (!Number.isInteger(days) || days < 0 || days > 365) {
      setActionError("Enter a date window from 0 to 365 days.");
      return;
    }

    setIsStarting(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const run = await startReconciliation(days);
      setShowStartConfirm(false);
      setActionMessage(
        `Reconciliation run ${run.id.slice(0, 8)} finished with status ${formatStatus(run.status)}.`,
      );
      await Promise.all([loadRuns(), loadRunDetail(run.id)]);
    } catch (error) {
      setActionError(getErrorMessage(error));
    } finally {
      setIsStarting(false);
    }
  }

  async function submitReview(
    candidateId: string,
    request: CandidateReviewRequest,
  ) {
    if (!selectedRunId) return;
    setReviewBusyId(candidateId);
    setActionError(null);
    setActionMessage(null);
    try {
      const result = await reviewReconciliationCandidate(candidateId, request);
      setActionMessage(
        `Candidate review recorded: ${formatStatus(result.action)}.`,
      );
      await loadRunDetail(selectedRunId);
    } catch (error) {
      throw error;
    } finally {
      setReviewBusyId(null);
    }
  }

  const canStart = /^\d+$/.test(dateWindowDays) &&
    Number(dateWindowDays) >= 0 &&
    Number(dateWindowDays) <= 365;

  return (
    <DashboardShell>
      <PageHeading
        description="Review recorded reconciliation runs, inspect deterministic match candidates, and approve or dismiss proposed payment relationships."
        title="Reconciliation"
        actions={
          selectedRunId ? (
            <Button
              onClick={() => {
                setSelectedRunId(null);
                setSelectedRun(null);
                setCandidates([]);
                setDetailError(null);
              }}
              variant="outline"
            >
              <ArrowLeft aria-hidden="true" />
              All runs
            </Button>
          ) : (
            <Button
              disabled={isStarting}
              onClick={() => {
                setActionError(null);
                setShowStartConfirm(true);
              }}
            >
              {isStarting ? (
                <LoaderCircle aria-hidden="true" className="animate-spin" />
              ) : (
                <SearchCheck aria-hidden="true" />
              )}
              Run reconciliation
            </Button>
          )
        }
      />

      <div className="space-y-5">
        {actionMessage ? (
          <div
            aria-live="polite"
            className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
            role="status"
          >
            <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            {actionMessage}
          </div>
        ) : null}
        {actionError ? (
          <div
            aria-live="assertive"
            className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
            role="alert"
          >
            <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            {actionError}
          </div>
        ) : null}

        {showStartConfirm ? (
          <Card className="rounded-xl border-amber-200 bg-amber-50/50 py-0 shadow-xs">
            <CardHeader className="px-5 pt-5 pb-2 sm:px-6">
              <CardTitle className="text-[15px]">
                Confirm reconciliation run
              </CardTitle>
              <CardDescription className="mt-1">
                This runs the deterministic matching service against current
                canonical invoices and bank transactions. It may create
                automatic allocations for eligible exact-reference matches.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-4 p-5 pt-3 sm:flex-row sm:items-end sm:justify-between sm:px-6">
              <label className="block max-w-xs text-sm font-medium">
                Date matching window (days)
                <input
                  aria-describedby="date-window-help"
                  className="mt-1.5 h-10 w-full rounded-md border border-input bg-white px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  max={365}
                  min={0}
                  onChange={(event) => setDateWindowDays(event.target.value)}
                  type="number"
                  value={dateWindowDays}
                />
                <span
                  className="mt-1 block text-xs font-normal text-muted-foreground"
                  id="date-window-help"
                >
                  Choose between 0 and 365 days.
                </span>
              </label>
              <div className="flex flex-wrap gap-2">
                <Button
                  disabled={isStarting}
                  onClick={() => setShowStartConfirm(false)}
                  variant="outline"
                >
                  Cancel
                </Button>
                <Button
                  disabled={!canStart || isStarting}
                  onClick={() => void confirmStart()}
                >
                  {isStarting ? (
                    <LoaderCircle aria-hidden="true" className="animate-spin" />
                  ) : (
                    <SearchCheck aria-hidden="true" />
                  )}
                  Confirm and run
                </Button>
              </div>
            </CardContent>
          </Card>
        ) : null}

        {selectedRunId ? (
          <section aria-label="Reconciliation run details" className="space-y-5">
            {detailLoading ? (
              <div
                aria-label="Loading reconciliation run"
                aria-live="polite"
                className="h-56 animate-pulse rounded-xl bg-muted"
                role="status"
              >
                <span className="sr-only">Loading reconciliation run</span>
              </div>
            ) : detailError ? (
              <RunFailure
                message={detailError}
                onRetry={() => void loadRunDetail(selectedRunId)}
              />
            ) : selectedRun ? (
              <>
                <Card className="rounded-xl border-border/80 py-0 shadow-xs">
                  <CardHeader className="px-5 pt-5 pb-4 sm:px-6">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div>
                        <CardTitle className="text-[15px]">
                          Run {selectedRun.id}
                        </CardTitle>
                        <CardDescription className="mt-1">
                          Started {formatDate(selectedRun.started_at)}
                          {selectedRun.completed_at
                            ? ` · Completed ${formatDate(selectedRun.completed_at)}`
                            : ""}
                          {" · "}Algorithm {selectedRun.algorithm_version}
                        </CardDescription>
                      </div>
                      <StatusBadge status={formatStatus(selectedRun.status)} />
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4 px-5 pb-5 sm:px-6">
                    {selectedRun.status === "failed" &&
                    selectedRun.error_details ? (
                      <p className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
                        This run failed. Error details were recorded by the
                        backend; internal error details are not displayed here.
                      </p>
                    ) : null}
                    <RunSummary run={selectedRun} />
                    <div className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50/70 p-3 text-xs leading-relaxed text-sky-950">
                      <Clock3
                        aria-hidden="true"
                        className="mt-0.5 size-4 shrink-0"
                      />
                      Run summary counts are the values recorded at completion.
                      Candidate review status and payment allocations below
                      reflect current records and may change after review.
                    </div>
                  </CardContent>
                </Card>

                <Card className="rounded-xl border-border/80 py-0 shadow-xs">
                  <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
                    <CardTitle className="text-[15px]">
                      Matching candidates
                    </CardTitle>
                    <CardDescription className="mt-1">
                      {candidateTotal.toLocaleString()} candidate
                      {candidateTotal === 1 ? "" : "s"} recorded for this run.
                      Scores rank candidates; they are not probabilities.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4 p-5 sm:p-6">
                    {detailError ? (
                      <RunFailure
                        message={detailError}
                        onRetry={() => void loadRunDetail(selectedRunId)}
                      />
                    ) : candidates.length === 0 ? (
                      <EmptyState
                        description="This run did not return any matching candidates. Run summary counts remain available above."
                        icon={Scale}
                        title="No candidates in this run"
                      />
                    ) : (
                      <>
                        <div className="space-y-4">
                          {candidates.map((details) => (
                            <CandidateCard
                              busy={reviewBusyId === details.candidate.id}
                              details={details}
                              key={details.candidate.id}
                              onReview={submitReview}
                            />
                          ))}
                        </div>
                        {candidates.length < candidateTotal ? (
                          <div className="flex justify-center pt-1">
                            <Button
                              disabled={detailLoadingMore}
                              onClick={() => void loadMoreCandidates()}
                              variant="outline"
                            >
                              {detailLoadingMore ? (
                                <LoaderCircle
                                  aria-hidden="true"
                                  className="animate-spin"
                                />
                              ) : (
                                <ChevronRight aria-hidden="true" />
                              )}
                              {detailLoadingMore
                                ? "Loading candidates…"
                                : "Load more candidates"}
                            </Button>
                          </div>
                        ) : null}
                        <p className="text-xs leading-relaxed text-muted-foreground">
                          The run API does not expose a run-specific list of
                          unmatched invoice IDs. Linked invoice payment details
                          and transaction allocation statuses are live values,
                          not historical snapshots.
                        </p>
                      </>
                    )}
                  </CardContent>
                </Card>
              </>
            ) : null}
          </section>
        ) : (
          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
              <CardTitle className="text-[15px]">Reconciliation runs</CardTitle>
              <CardDescription className="mt-1">
                {runsLoading
                  ? "Loading recorded runs…"
                  : `${runsTotal.toLocaleString()} runs recorded`}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              {runsError ? (
                <div className="p-5 sm:p-6">
                  <RunFailure message={runsError} onRetry={() => void loadRuns()} />
                </div>
              ) : runsLoading ? (
                <div
                  aria-label="Loading reconciliation runs"
                  aria-live="polite"
                  className="space-y-3 p-5"
                  role="status"
                >
                  <span className="sr-only">Loading reconciliation runs</span>
                  {[0, 1, 2].map((row) => (
                    <div
                      className="h-20 animate-pulse rounded-lg bg-muted"
                      key={row}
                    />
                  ))}
                </div>
              ) : runs.length === 0 ? (
                <div className="p-5 sm:p-6">
                  <EmptyState
                    description="Start a run after invoices and bank statement transactions have been normalized."
                    icon={Scale}
                    title="No reconciliation runs yet"
                  />
                </div>
              ) : (
                <ul className="divide-y divide-border/60">
                  {runs.map((run) => (
                    <li key={run.id}>
                      <button
                        className="flex w-full flex-col gap-3 px-5 py-4 text-left transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-ring sm:flex-row sm:items-center sm:justify-between sm:px-6"
                        onClick={() => void loadRunDetail(run.id)}
                        type="button"
                      >
                        <span className="min-w-0">
                          <span className="flex flex-wrap items-center gap-2">
                            <span className="truncate text-sm font-semibold">
                              Run {run.id}
                            </span>
                            <StatusBadge status={formatStatus(run.status)} />
                          </span>
                          <span className="mt-1 block text-xs text-muted-foreground">
                            {formatDate(run.started_at)} · {run.algorithm_version}
                          </span>
                        </span>
                        <span className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                          <span>
                            {summaryCount(run, "automatic_allocation_count")}{" "}
                            automatic allocations
                          </span>
                          <span>
                            {summaryCount(run, "requires_review_transactions")}{" "}
                            require review
                          </span>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {!runsError && runs.length < runsTotal && !runsLoading ? (
                <div className="flex justify-center border-t border-border/60 p-4">
                  <Button
                    disabled={runsLoadingMore}
                    onClick={() => void loadMoreRuns()}
                    variant="outline"
                  >
                    {runsLoadingMore ? (
                      <LoaderCircle
                        aria-hidden="true"
                        className="animate-spin"
                      />
                    ) : (
                      <ChevronRight aria-hidden="true" />
                    )}
                    {runsLoadingMore ? "Loading runs…" : "Load more runs"}
                  </Button>
                </div>
              ) : null}
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardShell>
  );
}
