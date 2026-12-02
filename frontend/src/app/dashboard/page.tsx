"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  FileUp,
  SearchCheck,
} from "lucide-react";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { EmptyState } from "@/components/dashboard/empty-state";
import { MetricCard } from "@/components/dashboard/metric-card";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  getDashboardData,
  type DashboardData,
  type Finding,
  type ReconciliationRun,
} from "@/lib/api-client";

function summaryNumber(summary: Record<string, unknown>, key: string): number {
  const value = summary[key];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function reconciliationCounts(run: ReconciliationRun) {
  const { summary } = run;
  const fullyAllocated = summaryNumber(summary, "fully_allocated_transactions");
  const partiallyAllocated = summaryNumber(
    summary,
    "partially_allocated_transactions",
  );
  const unallocated = summaryNumber(summary, "unallocated_transactions");
  const requiresReview = summaryNumber(summary, "requires_review_transactions");
  const classified = fullyAllocated + partiallyAllocated + unallocated + requiresReview;

  return {
    allocated: fullyAllocated + partiallyAllocated,
    classified,
    requiresReview,
  };
}

function latestCompletedRun(runs: ReconciliationRun[]) {
  return runs.find((run) => run.status === "completed");
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function formatStatus(status: string) {
  return status
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function findingReferences(finding: Finding) {
  const references = [
    finding.invoice_id ? `Invoice ${finding.invoice_id.slice(0, 8)}` : null,
    finding.bank_transaction_id
      ? `Transaction ${finding.bank_transaction_id.slice(0, 8)}`
      : null,
    finding.vendor_id ? `Vendor ${finding.vendor_id.slice(0, 8)}` : null,
  ].filter((reference): reference is string => reference !== null);

  return references.length ? references.join(" · ") : "No linked record IDs";
}

function LoadingDashboard() {
  return (
    <div
      aria-label="Loading dashboard data"
      aria-live="polite"
      className="animate-pulse"
      role="status"
    >
      <span className="sr-only">Loading dashboard data</span>
      <div className="mb-7 h-16 max-w-md rounded-lg bg-muted" />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div className="h-36 rounded-xl bg-muted" key={index} />
        ))}
      </div>
      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <div className="h-72 rounded-xl bg-muted" />
        <div className="h-72 rounded-xl bg-muted" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <div className="h-56 rounded-xl bg-muted" />
        <div className="h-56 rounded-xl bg-muted" />
      </div>
    </div>
  );
}

function DashboardFailure({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <div
      aria-live="polite"
      className="rounded-xl border border-rose-200 bg-white px-6 py-12 text-center"
      role="alert"
    >
      <span className="mx-auto flex size-11 items-center justify-center rounded-full bg-rose-50 text-rose-700">
        <AlertCircle aria-hidden="true" className="size-5" />
      </span>
      <h2 className="mt-4 text-base font-semibold">Dashboard data unavailable</h2>
      <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">
        {message}
      </p>
      <button
        className={`${buttonVariants({ variant: "outline" })} mt-5`}
        onClick={onRetry}
        type="button"
      >
        Try again
      </button>
    </div>
  );
}

function DashboardContent({ data }: { data: DashboardData }) {
  const completedRun = latestCompletedRun(data.reconciliationRuns);
  const latestRunCounts = completedRun
    ? reconciliationCounts(completedRun)
    : null;
  const progress =
    latestRunCounts && latestRunCounts.classified > 0
      ? Math.round(
          (latestRunCounts.allocated / latestRunCounts.classified) * 100,
        )
      : undefined;

  const metrics = [
    {
      label: "Total invoices",
      value: data.invoiceCount.toLocaleString(),
      detail:
        data.invoiceCount === 0
          ? "No canonical invoices"
          : "Canonical invoices",
      icon: "receipt",
      tone: "green",
    },
    {
      label: "Bank transactions",
      value: data.transactionCount.toLocaleString(),
      detail:
        data.transactionCount === 0
          ? "No canonical transactions"
          : "Canonical transactions",
      icon: "landmark",
      tone: "slate",
    },
    {
      label: "Reconciliation progress",
      value: progress === undefined ? "—" : `${progress}%`,
      detail: completedRun
        ? latestRunCounts?.classified
          ? `${latestRunCounts.allocated} of ${latestRunCounts.classified} transactions allocated in latest completed run`
          : "Latest completed run has no allocation summary"
        : "No completed reconciliation run",
      icon: "chart",
      tone: "blue",
      ...(progress === undefined ? {} : { progress }),
    },
    {
      label: "Open findings",
      value: data.openFindingCount.toLocaleString(),
      detail:
        data.openFindingCount === 0
          ? "No findings with open status"
          : "Potential findings requiring review",
      icon: "alert",
      tone: "amber",
    },
  ] as const;

  return (
    <>
      <PageHeading
        description="A live view of canonical financial records and investigation activity."
        eyebrow="Live data from LedgerLens API"
        title="Financial overview"
      />

      <section
        aria-label="Financial overview metrics"
        className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        {metrics.map((metric) => (
          <MetricCard key={metric.label} {...metric} />
        ))}
      </section>

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1.1fr)_minmax(340px,0.9fr)]">
        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent reconciliation</CardTitle>
              <CardDescription className="mt-1">
                Latest runs and their recorded allocation summaries
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/reconciliation"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {data.reconciliationRuns.length ? (
              <ul className="divide-y divide-border/60">
                {data.reconciliationRuns.map((run) => {
                  const counts = reconciliationCounts(run);
                  const runDate = run.completed_at ?? run.started_at;
                  return (
                    <li
                      className="flex items-start justify-between gap-3 px-5 py-4"
                      key={run.id}
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">
                          Reconciliation run {run.id.slice(0, 8)}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {formatDate(runDate)}
                        </p>
                        <p className="mt-2 text-xs text-muted-foreground">
                          {counts.classified
                            ? `${counts.allocated} allocated of ${counts.classified} classified · ${counts.requiresReview} require review`
                            : "Allocation summary unavailable"}
                        </p>
                      </div>
                      <StatusBadge
                        className="mt-0.5 shrink-0"
                        status={formatStatus(run.status)}
                      />
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="p-5">
                <EmptyState
                  description="A reconciliation run will appear here after the backend has processed records."
                  icon={FileUp}
                  title="No reconciliation runs"
                />
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent findings</CardTitle>
              <CardDescription className="mt-1">
                Open candidate findings; not fraud determinations
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/anomalies"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {data.openFindings.length ? (
              <ul className="divide-y divide-border/60">
                {data.openFindings.map((finding) => (
                  <li
                    className="flex items-start justify-between gap-3 px-5 py-4"
                    key={finding.id}
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">
                        {finding.title}
                      </p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {findingReferences(finding)}
                      </p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {formatDate(finding.created_at)} ·{" "}
                        {formatStatus(finding.status)}
                      </p>
                    </div>
                    <StatusBadge
                      className="mt-0.5 shrink-0 capitalize"
                      status={finding.severity}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-5">
                <EmptyState
                  description={
                    data.openFindingCount
                      ? "No recent open findings were returned."
                      : "There are currently no findings with open status."
                  }
                  icon={AlertCircle}
                  title="No open findings"
                />
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <section className="mt-6">
        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent investigations</CardTitle>
              <CardDescription className="mt-1">
                Questions, related findings, and persisted workflow status
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/investigations"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {data.investigations.length ? (
              <ul className="divide-y divide-border/60">
                {data.investigations.map((investigation) => (
                  <li
                    className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
                    key={investigation.id}
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                        <SearchCheck aria-hidden="true" className="size-[18px]" />
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">
                          {investigation.user_question}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {investigation.related_finding_ids.length} related{" "}
                          {investigation.related_finding_ids.length === 1
                            ? "finding"
                            : "findings"}{" "}
                          · {formatDate(investigation.completed_at ?? investigation.started_at)}
                        </p>
                      </div>
                    </div>
                    <StatusBadge
                      className="w-fit"
                      status={formatStatus(investigation.status)}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-5">
                <EmptyState
                  description="Completed or in-progress investigations will appear here."
                  icon={SearchCheck}
                  title="No investigations"
                />
              </div>
            )}
          </CardContent>
        </Card>
      </section>

      <section
        aria-label="Dashboard navigation shortcuts"
        className="mt-6 grid gap-3 sm:grid-cols-2"
      >
        <Link
          className={buttonVariants({
            className: "h-auto justify-between px-3.5 py-3",
            variant: "outline",
          })}
          href="/documents"
        >
          <span className="flex items-center gap-3">
            <FileUp aria-hidden="true" className="size-4 text-primary" />
            Documents
          </span>
          <ArrowUpRight aria-hidden="true" className="size-4" />
        </Link>
        <Link
          className={buttonVariants({
            className: "h-auto justify-between px-3.5 py-3",
            variant: "outline",
          })}
          href="/investigations"
        >
          <span className="flex items-center gap-3">
            <SearchCheck aria-hidden="true" className="size-4 text-primary" />
            Investigations
          </span>
          <ArrowUpRight aria-hidden="true" className="size-4" />
        </Link>
      </section>
    </>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getDashboardData());
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "The dashboard could not load data from the LedgerLens API.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    getDashboardData()
      .then((result) => {
        if (active) setData(result);
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(
            caught instanceof Error
              ? caught.message
              : "The dashboard could not load data from the LedgerLens API.",
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <DashboardShell>
      {loading ? (
        <LoadingDashboard />
      ) : error ? (
        <DashboardFailure message={error} onRetry={() => void loadData()} />
      ) : data ? (
        <DashboardContent data={data} />
      ) : null}
    </DashboardShell>
  );
}
