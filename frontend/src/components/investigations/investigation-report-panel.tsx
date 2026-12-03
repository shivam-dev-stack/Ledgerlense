"use client";

import { useState } from "react";
import {
  AlertCircle,
  Download,
  FileText,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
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
import {
  getInvestigationReport,
  getInvestigationReportMarkdown,
  type InvestigationReportDocument,
  type InvestigationReportFindingAnalysis,
  type InvestigationStatus,
} from "@/lib/api-client";
import {
  canGenerateInvestigationReport,
  getInvestigationStatusPresentation,
} from "@/lib/investigation-status";
import { formatCurrencyAmount } from "@/lib/formatters";

const SEVERITIES = ["critical", "high", "medium", "low"] as const;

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

function ClaimList({
  title,
  claims,
  muted = false,
}: {
  title: string;
  claims: { statement: string; evidence_ids: string[]; record_ids: string[] }[];
  muted?: boolean;
}) {
  if (!claims.length) return null;
  return (
    <section>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {title}
      </h3>
      <div className="space-y-2">
        {claims.map((claim, index) => (
          <article
            className={`rounded-lg border p-3 ${
              muted ? "border-border/70 bg-slate-50" : "border-border/70 bg-white"
            }`}
            key={`${index}-${claim.statement}`}
          >
            <p className="text-sm leading-relaxed">{claim.statement}</p>
            <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-muted-foreground">
              {claim.evidence_ids.length ? (
                <span>Evidence: {claim.evidence_ids.join(", ")}</span>
              ) : null}
              {claim.record_ids.length ? (
                <span>Records: {claim.record_ids.join(", ")}</span>
              ) : null}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function AmountSummary({
  analysis,
}: {
  analysis: InvestigationReportFindingAnalysis;
}) {
  const values = [
    ["Expected", analysis.expected_amount],
    ["Observed", analysis.observed_amount],
    ["Difference", analysis.difference_amount],
  ] as const;
  const available = values.some(([, value]) => value !== null);
  if (!available) return null;

  return (
    <dl className="grid gap-2 rounded-lg border border-border/70 bg-slate-50 p-3 text-xs sm:grid-cols-3">
      {values.map(([label, value]) =>
        value !== null ? (
          <div key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="mt-1 font-semibold tabular-nums">
              {analysis.currency
                ? formatCurrencyAmount(value, analysis.currency)
                : `${value}`}
            </dd>
          </div>
        ) : null,
      )}
    </dl>
  );
}

function FindingAnalysis({
  analyses,
  severity,
}: {
  analyses: InvestigationReportFindingAnalysis[];
  severity: (typeof SEVERITIES)[number];
}) {
  const items = analyses.filter((item) => item.severity === severity);
  if (!items.length) return null;

  return (
    <section>
      <div className="mb-2 flex items-center gap-2">
        <StatusBadge status={formatStatus(severity)} />
        <h3 className="text-sm font-semibold">
          {items.length} {items.length === 1 ? "finding" : "findings"}
        </h3>
      </div>
      <div className="space-y-3">
        {items.map((analysis) => (
          <article
            className="rounded-lg border border-border/70 bg-white p-4"
            key={analysis.finding_id}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold">{analysis.title}</h4>
                <p className="mt-1 text-xs text-muted-foreground">
                  {formatStatus(analysis.finding_type)} · Rule {analysis.rule_id}
                  {" · "}Version {analysis.rule_version}
                </p>
              </div>
              <StatusBadge status={formatStatus(analysis.review_status)} />
            </div>

            <p className="mt-3 text-sm leading-relaxed">
              {analysis.review_explanation}
            </p>

            <div className="mt-3">
              <AmountSummary analysis={analysis} />
            </div>

            {analysis.related_records.length ? (
              <section className="mt-3">
                <h5 className="text-xs font-medium text-muted-foreground">
                  Related canonical records
                </h5>
                <ul className="mt-1 space-y-1">
                  {analysis.related_records.map((record) => (
                    <li
                      className="text-xs"
                      key={`${record.record_type}-${record.record_id}`}
                    >
                      <span className="font-medium">
                        {formatStatus(record.record_type)}
                      </span>
                      {" · "}
                      <span className="break-all font-mono">{record.record_id}</span>
                      {record.amount !== null && record.currency
                        ? ` · ${formatCurrencyAmount(record.amount, record.currency)}`
                        : ""}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}

            {analysis.evidence_ids.length ? (
              <p className="mt-3 break-words text-xs text-muted-foreground">
                Evidence IDs: {analysis.evidence_ids.join(", ")}
              </p>
            ) : (
              <p className="mt-3 text-xs text-amber-800">
                This finding could not be fully verified because evidence was
                unavailable.
              </p>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

export function InvestigationReportPanel({
  investigationId,
  investigationStatus,
}: {
  investigationId: string;
  investigationStatus: InvestigationStatus;
}) {
  const [report, setReport] = useState<InvestigationReportDocument | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function generateReport() {
    setIsLoading(true);
    setError(null);
    try {
      const response = await getInvestigationReport(investigationId);
      setReport(response.report);
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "The report could not be generated or loaded.",
      );
    } finally {
      setIsLoading(false);
    }
  }

  async function downloadMarkdown() {
    setIsDownloading(true);
    setError(null);
    try {
      const markdown = await getInvestigationReportMarkdown(investigationId);
      const url = URL.createObjectURL(
        new Blob([markdown], { type: "text/markdown;charset=utf-8" }),
      );
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `investigation-${investigationId}.md`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(
        downloadError instanceof Error
          ? downloadError.message
          : "The Markdown report could not be downloaded.",
      );
    } finally {
      setIsDownloading(false);
    }
  }

  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="px-5 pt-5 pb-3 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2 text-[15px]">
              <FileText aria-hidden="true" className="size-4" />
              Investigation report
            </CardTitle>
            <CardDescription className="mt-1">
              Immutable snapshot generated from the completed investigation.
            </CardDescription>
          </div>
          {canGenerateInvestigationReport(investigationStatus) ? (
            <div className="flex flex-wrap gap-2">
              {report ? (
                <Button
                  disabled={isDownloading}
                  onClick={downloadMarkdown}
                  variant="outline"
                >
                  {isDownloading ? (
                    <LoaderCircle
                      aria-hidden="true"
                      className="animate-spin"
                    />
                  ) : (
                    <Download aria-hidden="true" />
                  )}
                  Download Markdown
                </Button>
              ) : null}
              <Button disabled={isLoading} onClick={generateReport}>
                {isLoading ? (
                  <LoaderCircle aria-hidden="true" className="animate-spin" />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                {report ? "Open saved report" : "Generate report"}
              </Button>
            </div>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="space-y-4 p-5 pt-2 sm:px-6">
        {!canGenerateInvestigationReport(investigationStatus) ? (
          <div
            className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm text-sky-950"
            role="status"
          >
            <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            A report is available only after the backend completes synthesis.
          </div>
        ) : null}
        {canGenerateInvestigationReport(investigationStatus) ? (
          <p className="text-xs text-muted-foreground" role="status">
            {getInvestigationStatusPresentation(investigationStatus).description}
          </p>
        ) : null}

        {error ? (
          <div
            aria-live="polite"
            className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
            role="alert"
          >
            <div className="flex items-start justify-between gap-3">
              <span>{error}</span>
              <Button
                onClick={generateReport}
                size="sm"
                variant="outline"
              >
                <RefreshCw aria-hidden="true" />
                Retry
              </Button>
            </div>
          </div>
        ) : null}

        {isLoading && !report ? (
          <div
            aria-live="polite"
            className="flex h-32 items-center justify-center rounded-lg border border-border/70"
            role="status"
          >
            <LoaderCircle aria-hidden="true" className="animate-spin" />
            <span className="ml-2 text-sm text-muted-foreground">
              Generating or retrieving report…
            </span>
          </div>
        ) : report ? (
          <div className="space-y-5">
            <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950">
              <ShieldAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <p>
                Report version {report.version} was generated{" "}
                {formatDate(report.generated_at)}. Finding review statuses may
                have changed after this snapshot; this report is not a
                real-time finding status. The backend does not expose a
                regeneration endpoint.
              </p>
            </div>

            <section>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Executive summary
              </h3>
              <p className="mt-2 text-sm leading-relaxed">
                {report.executive_summary.statement}
              </p>
            </section>

            <dl className="grid gap-3 rounded-lg border border-border/70 p-4 text-xs sm:grid-cols-2">
              <div>
                <dt className="text-muted-foreground">Investigation objective</dt>
                <dd className="mt-1 leading-relaxed">{report.investigation_objective}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Report title</dt>
                <dd className="mt-1 font-medium">{report.title}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Investigation ID</dt>
                <dd className="mt-1 break-all font-mono">{report.investigation_id}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Generation timestamp</dt>
                <dd className="mt-1">{formatDate(report.generated_at)}</dd>
              </div>
            </dl>

            {report.findings_overview.length ? (
              <section>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Findings grouped by severity
                </h3>
                <div className="space-y-4">
                  {SEVERITIES.map((severity) => (
                    <FindingAnalysis
                      analyses={report.detailed_finding_analysis}
                      key={severity}
                      severity={severity}
                    />
                  ))}
                </div>
              </section>
            ) : (
              <EmptyState
                description="The report contains no finding overview entries."
                icon={FileText}
                title="No findings in report"
              />
            )}

            <ClaimList
              claims={report.verified_observations}
              title="Verified observations"
            />
            <ClaimList
              claims={report.potential_explanations}
              title="Potential explanations"
              muted
            />
            <ClaimList
              claims={report.unverified_hypotheses}
              title="Unverified hypotheses"
              muted
            />

            {report.evidence_references.length ? (
              <section>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Evidence references
                </h3>
                <ul className="space-y-2">
                  {report.evidence_references.map((evidence) => (
                    <li
                      className="rounded-lg border border-border/70 p-3 text-xs"
                      key={evidence.evidence_id}
                    >
                      <p className="font-medium">{evidence.description}</p>
                      <p className="mt-1 break-all font-mono text-muted-foreground">
                        Evidence {evidence.evidence_id} · Finding {evidence.finding_id}
                        {" · "}
                        {formatStatus(evidence.source_entity_type)}{" "}
                        {evidence.source_entity_id}
                        {evidence.source_document_id
                          ? ` · Document ${evidence.source_document_id}`
                          : ""}
                        {evidence.source_page_number !== null
                          ? ` · PDF page ${evidence.source_page_number}`
                          : ""}
                        {evidence.source_row_number !== null
                          ? ` · CSV row ${evidence.source_row_number}`
                          : ""}
                      </p>
                      {evidence.quoted_text ? (
                        <blockquote className="mt-2 border-l-2 border-slate-300 pl-2 text-muted-foreground">
                          {evidence.quoted_text}
                        </blockquote>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </section>
            ) : (
              <p className="text-xs text-amber-800">
                No evidence references were available in this report snapshot.
              </p>
            )}

            {report.recommended_human_review_actions.length ? (
              <section>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Recommended human review actions
                </h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {report.recommended_human_review_actions.map((action, index) => (
                    <li key={`${index}-${action}`}>{action}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            {report.unresolved_questions.length ? (
              <section>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Unresolved questions
                </h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {report.unresolved_questions.map((question, index) => (
                    <li key={`${index}-${question}`}>{question}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            {report.limitations_and_disclaimers.length ? (
              <section>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Limitations and disclaimers
                </h3>
                <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
                  {report.limitations_and_disclaimers.map((limitation, index) => (
                    <li key={`${index}-${limitation}`}>{limitation}</li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        ) : (
          !error && (
            <EmptyState
              description={
                canGenerateInvestigationReport(investigationStatus)
                  ? "Generate a report to create or retrieve this investigation's immutable snapshot."
                  : "The report can be opened after the investigation reaches completed status."
              }
              icon={FileText}
              title="No report loaded"
            />
          )
        )}
      </CardContent>
    </Card>
  );
}
