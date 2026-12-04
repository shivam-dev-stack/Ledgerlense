"use client";

import {
  AlertCircle,
  LoaderCircle,
  Play,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { AnomalyDetectionRun } from "@/lib/api-client";

function formatLabel(value: string) {
  return value
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function formatRunDate(value: string | null) {
  if (!value) return "In progress";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
}

export function RunAnomalyDetectionButton({
  isRunning,
  disabled = false,
  onRun,
}: {
  isRunning: boolean;
  disabled?: boolean;
  onRun: () => void;
}) {
  return (
    <Button
      disabled={isRunning || disabled}
      onClick={onRun}
      type="button"
    >
      {isRunning ? (
        <LoaderCircle aria-hidden="true" className="animate-spin" />
      ) : (
        <Play aria-hidden="true" />
      )}
      {isRunning ? "Running detection…" : "Run anomaly detection"}
    </Button>
  );
}

export function AnomalyDetectionRunCard({
  latestRun,
  isLoading,
  isRunning,
  error,
  onRetry,
}: {
  latestRun: AnomalyDetectionRun | null;
  isLoading: boolean;
  isRunning: boolean;
  error: string | null;
  onRetry?: () => void;
}) {
  const ruleSkips = Object.entries(latestRun?.summary.rule_skips ?? {});
  const findingCount = latestRun?.summary.finding_count ?? 0;
  const newFindings = latestRun?.summary.new_findings;
  const existingFindings = latestRun?.summary.previously_detected_findings;
  const preservedDismissed = latestRun?.summary.dismissed_findings_preserved;

  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-[15px]">
              Latest anomaly detection run
            </CardTitle>
            <CardDescription className="mt-1">
              {isRunning
                ? "Running deterministic rules across canonical invoices, bank transactions, and allocations…"
                : latestRun
                  ? `Rule set ${latestRun.rule_set_version} · Started ${formatRunDate(latestRun.started_at)}`
                  : "Execute deterministic rules against canonical records and reconciliation allocations."}
            </CardDescription>
          </div>
          {latestRun ? (
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={formatLabel(latestRun.status)} />
              <StatusBadge
                status={`${findingCount.toLocaleString()} ${findingCount === 1 ? "finding" : "findings"}`}
              />
            </div>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="p-5 sm:p-6">
        {isLoading && !latestRun ? (
          <div
            aria-label="Loading latest anomaly detection run"
            aria-live="polite"
            className="h-20 animate-pulse rounded-lg bg-muted"
            role="status"
          >
            <span className="sr-only">Loading latest anomaly detection run</span>
          </div>
        ) : error && !latestRun ? (
          <div className="space-y-3">
            <div
              aria-live="assertive"
              className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
              role="alert"
            >
              <AlertCircle
                aria-hidden="true"
                className="mt-0.5 size-4 shrink-0"
              />
              <span>{error}</span>
            </div>
            {onRetry ? (
              <Button
                onClick={onRetry}
                size="sm"
                type="button"
                variant="outline"
              >
                <RefreshCw aria-hidden="true" />
                Retry
              </Button>
            ) : null}
          </div>
        ) : !latestRun ? (
          <EmptyState
            description="No anomaly detection run has been executed yet. Click Run anomaly detection above to evaluate canonical records."
            icon={ShieldCheck}
            title="No anomaly detection runs yet"
          />
        ) : (
          <div className="space-y-4">
            {error ? (
              <div
                aria-live="assertive"
                className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
                role="alert"
              >
                <AlertCircle
                  aria-hidden="true"
                  className="mt-0.5 size-4 shrink-0"
                />
                <span>{error}</span>
              </div>
            ) : null}

            <dl className="grid gap-3 text-xs sm:grid-cols-4">
              <div className="rounded-lg border border-border/60 bg-slate-50/70 p-3">
                <dt className="text-muted-foreground">Total findings</dt>
                <dd className="mt-1 text-base font-semibold tabular-nums">
                  {findingCount.toLocaleString()}
                </dd>
              </div>
              <div className="rounded-lg border border-border/60 bg-slate-50/70 p-3">
                <dt className="text-muted-foreground">New findings</dt>
                <dd className="mt-1 text-base font-semibold tabular-nums">
                  {typeof newFindings === "number"
                    ? newFindings.toLocaleString()
                    : "—"}
                </dd>
              </div>
              <div className="rounded-lg border border-border/60 bg-slate-50/70 p-3">
                <dt className="text-muted-foreground">Existing findings</dt>
                <dd className="mt-1 text-base font-semibold tabular-nums">
                  {typeof existingFindings === "number"
                    ? existingFindings.toLocaleString()
                    : "—"}
                </dd>
              </div>
              <div className="rounded-lg border border-border/60 bg-slate-50/70 p-3">
                <dt className="text-muted-foreground">Dismissed preserved</dt>
                <dd className="mt-1 text-base font-semibold tabular-nums">
                  {typeof preservedDismissed === "number"
                    ? preservedDismissed.toLocaleString()
                    : "—"}
                </dd>
              </div>
            </dl>

            <div className="rounded-lg border border-border/70 bg-white p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Rule evaluation &amp; skips
              </p>
              {ruleSkips.length ? (
                <ul className="mt-2 space-y-2">
                  {ruleSkips.map(([ruleName, skipInfo]) => (
                    <li
                      className="flex flex-col gap-1 text-xs sm:flex-row sm:items-center sm:justify-between"
                      key={ruleName}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-foreground">
                          {formatLabel(ruleName)}
                        </span>
                        <StatusBadge status={formatLabel(skipInfo.status)} />
                      </div>
                      <span className="text-muted-foreground">
                        {skipInfo.reason ??
                          (typeof skipInfo.vendors_with_insufficient_history ===
                          "number"
                            ? `${skipInfo.vendors_with_insufficient_history} vendors below minimum history (${skipInfo.minimum_prior_payments ?? "—"})`
                            : "Evaluated")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1.5 text-xs text-muted-foreground">
                  All detection rules evaluated cleanly without rule skips.
                </p>
              )}
              <p className="mt-2 break-all font-mono text-[11px] text-muted-foreground">
                Run {latestRun.id} · Completed{" "}
                {formatRunDate(latestRun.completed_at)}
              </p>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
