"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  CircleHelp,
  FileSearch,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { EmptyState } from "@/components/dashboard/empty-state";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  getFinding,
  getInvestigation,
  retryInvestigation,
  type Finding,
  type Investigation,
  type InvestigationMaterialClaim,
} from "@/lib/api-client";
import {
  canGenerateInvestigationReport,
  getInvestigationStatusPresentation,
} from "@/lib/investigation-status";
import { InvestigationReportPanel } from "@/components/investigations/investigation-report-panel";

function formatStatus(value: string) {
  return value
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function formatDate(value: string | null) {
  if (!value) return "Not completed";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
}

function metadataCount(metadata: Record<string, unknown>, key: string) {
  const value = metadata[key];
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : null;
}

function NodeList({ nodes }: { nodes: unknown }) {
  if (!Array.isArray(nodes)) return null;
  const names = nodes.filter((value): value is string => typeof value === "string");
  if (!names.length) return null;
  return (
    <ol className="mt-2 flex flex-wrap gap-2">
      {names.map((name, index) => (
        <li
          className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] text-slate-700"
          key={`${index}-${name}`}
        >
          {formatStatus(name)}
        </li>
      ))}
    </ol>
  );
}

function ClaimCard({
  claim,
  title,
  tone = "neutral",
}: {
  claim: InvestigationMaterialClaim;
  title: string;
  tone?: "neutral" | "green" | "amber";
}) {
  const color =
    tone === "green"
      ? "border-emerald-200 bg-emerald-50/50"
      : tone === "amber"
        ? "border-amber-200 bg-amber-50/50"
        : "border-border/70 bg-white";

  return (
    <article className={`rounded-lg border p-4 ${color}`}>
      <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {title}
      </h4>
      <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed">
        {claim.statement}
      </p>
      {claim.evidence_ids.length || claim.record_ids.length ? (
        <div className="mt-3 space-y-2 border-t border-border/60 pt-2 text-[11px]">
          {claim.evidence_ids.length ? (
            <div>
              <p className="font-medium text-muted-foreground">
                Evidence IDs cited
              </p>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {claim.evidence_ids.map((id) => (
                  <li
                    className="break-all rounded bg-white/80 px-2 py-1 font-mono"
                    key={id}
                  >
                    {id}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {claim.record_ids.length ? (
            <div>
              <p className="font-medium text-muted-foreground">
                Canonical record IDs cited
              </p>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {claim.record_ids.map((id) => (
                  <li
                    className="break-all rounded bg-white/80 px-2 py-1 font-mono"
                    key={id}
                  >
                    {id}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : (
        <p className="mt-2 text-xs text-amber-800">
          No evidence or canonical record IDs were supplied for this statement.
        </p>
      )}
    </article>
  );
}

function InvestigationContent({
  investigation,
  findings,
  unavailableFindingIds,
  isRetrying,
  retryError,
  onRetryInvestigation,
}: {
  investigation: Investigation;
  findings: Finding[];
  unavailableFindingIds: string[];
  isRetrying: boolean;
  retryError: string | null;
  onRetryInvestigation: () => void;
}) {
  const synthesis = investigation.final_report;
  const evidenceById = useMemo(() => {
    const map = new Map<string, Finding["evidence"][number]>();
    for (const finding of findings) {
      for (const evidence of finding.evidence) map.set(evidence.id, evidence);
    }
    return map;
  }, [findings]);
  const metadata = investigation.execution_metadata;
  const statusPresentation = getInvestigationStatusPresentation(
    investigation.status,
  );
  const toolCallCount = metadataCount(metadata, "tool_call_count");
  const evidenceCount = metadataCount(metadata, "evidence_count");

  return (
    <div className="space-y-5">
      <Card className="rounded-xl border-border/80 py-0 shadow-xs">
        <CardHeader className="px-5 pt-5 pb-3 sm:px-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={statusPresentation.label} />
                <span className="text-xs text-muted-foreground">
                  {investigation.related_finding_ids.length} related{" "}
                  {investigation.related_finding_ids.length === 1
                    ? "finding"
                    : "findings"}
                </span>
              </div>
              <CardTitle className="mt-3 text-lg">
                Investigation {investigation.id}
              </CardTitle>
              <CardDescription className="mt-2 max-w-3xl whitespace-pre-wrap leading-relaxed">
                {investigation.user_question}
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4 px-5 pb-5 sm:px-6">
          <dl className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-muted-foreground">Started</dt>
              <dd className="mt-1 font-medium">{formatDate(investigation.started_at)}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Completed</dt>
              <dd className="mt-1 font-medium">
                {formatDate(investigation.completed_at)}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Workflow</dt>
              <dd className="mt-1 break-all font-medium">
                {investigation.workflow_version}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Model</dt>
              <dd className="mt-1 break-all font-medium">
                {investigation.model_name}
              </dd>
            </div>
          </dl>

          {investigation.status === "running" ? (
            <div
              aria-live="polite"
              className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm text-sky-950"
              role="status"
            >
              <LoaderCircle
                aria-hidden="true"
                className="mt-0.5 size-4 shrink-0 animate-spin"
              />
              The backend reports this investigation is running. Refresh this
              detail to retrieve its latest persisted status.
            </div>
          ) : null}

          {investigation.status === "failed" ? (
            <div
              aria-live="polite"
              className="space-y-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
              role="alert"
            >
              <div className="flex items-start gap-2">
                <AlertCircle
                  aria-hidden="true"
                  className="mt-0.5 size-4 shrink-0"
                />
                <div>
                  <p className="font-semibold">Investigation did not complete</p>
                  {investigation.error_summary ? (
                    <p className="mt-1 text-xs">
                      Error code:{" "}
                      {typeof investigation.error_summary.code === "string"
                        ? investigation.error_summary.code
                        : "unavailable"}
                      {typeof investigation.error_summary.error_category ===
                      "string"
                        ? ` · Category: ${formatStatus(investigation.error_summary.error_category)}`
                        : ""}
                      {typeof investigation.error_summary.provider_status ===
                      "string"
                        ? ` · Provider: ${investigation.error_summary.provider_status}`
                        : ""}
                      {typeof investigation.error_summary.attempts === "number"
                        ? ` · Attempts: ${investigation.error_summary.attempts}`
                        : ""}
                    </p>
                  ) : null}
                  {typeof investigation.error_summary?.detail === "string" ? (
                    <p className="mt-1 text-xs">
                      {investigation.error_summary.detail}
                    </p>
                  ) : null}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  disabled={isRetrying}
                  onClick={onRetryInvestigation}
                  size="sm"
                  type="button"
                  variant="outline"
                >
                  {isRetrying ? (
                    <LoaderCircle
                      aria-hidden="true"
                      className="animate-spin"
                    />
                  ) : (
                    <RefreshCw aria-hidden="true" />
                  )}
                  {isRetrying ? "Retrying…" : "Retry investigation"}
                </Button>
                {retryError ? (
                  <span className="text-xs text-rose-800">{retryError}</span>
                ) : null}
              </div>
            </div>
          ) : null}

          {investigation.status !== "running" &&
          investigation.status !== "failed" ? (
            <div
              aria-live="polite"
              className={`space-y-2 rounded-lg border p-3 text-sm ${
                investigation.status === "completed_with_evidence"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-950"
                  : "border-amber-200 bg-amber-50 text-amber-950"
              }`}
              role="status"
            >
              <p>{statusPresentation.description}</p>
              {investigation.status === "partially_investigated" &&
              typeof investigation.error_summary?.detail === "string" ? (
                <p className="text-xs">
                  {investigation.error_summary.detail}
                </p>
              ) : null}
              {investigation.status === "partially_investigated" ? (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Button
                    disabled={isRetrying}
                    onClick={onRetryInvestigation}
                    size="sm"
                    type="button"
                    variant="outline"
                  >
                    {isRetrying ? (
                      <LoaderCircle
                        aria-hidden="true"
                        className="animate-spin"
                      />
                    ) : (
                      <RefreshCw aria-hidden="true" />
                    )}
                    {isRetrying ? "Retrying…" : "Retry investigation"}
                  </Button>
                  {retryError ? (
                    <span className="text-xs text-rose-800">{retryError}</span>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {toolCallCount !== null || evidenceCount !== null ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {toolCallCount !== null ? (
                <div className="rounded-lg border border-border/70 bg-slate-50 p-3">
                  <p className="text-xs text-muted-foreground">Tool calls executed</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums">
                    {toolCallCount}
                  </p>
                </div>
              ) : null}
              {evidenceCount !== null ? (
                <div className="rounded-lg border border-border/70 bg-slate-50 p-3">
                  <p className="text-xs text-muted-foreground">
                    Evidence records retrieved
                  </p>
                  <p className="mt-1 text-lg font-semibold tabular-nums">
                    {evidenceCount}
                  </p>
                </div>
              ) : null}
              {Array.isArray(metadata.completed_nodes) ? (
                <div className="rounded-lg border border-border/70 bg-slate-50 p-3 sm:col-span-2">
                  <p className="text-xs font-medium text-muted-foreground">
                    Workflow nodes completed
                  </p>
                  <NodeList nodes={metadata.completed_nodes} />
                </div>
              ) : null}
            </div>
          ) : null}
        </CardContent>
      </Card>

      {synthesis ? (
        <>
          <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm text-amber-950">
            <ShieldAlert
              aria-hidden="true"
              className="mt-0.5 size-5 shrink-0"
            />
            <p>
              The following synthesis was generated by the investigation
              workflow from retrieved records. It is not a verified verdict or
              a fraud determination. Claims show the evidence and record IDs
              returned with them.
            </p>
          </div>

          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="px-5 pt-5 pb-3 sm:px-6">
              <CardTitle className="text-[15px]">Investigation synthesis</CardTitle>
              <CardDescription className="mt-1">
                Persisted workflow result; report generation is not included in
                this view.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5 p-5 pt-2 sm:px-6">
              <ClaimCard
                claim={synthesis.summary}
                title="Summary from investigation workflow"
                tone="green"
              />

              {synthesis.findings_reviewed.length ? (
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Findings reviewed by workflow
                  </h3>
                  <ul className="space-y-2">
                    {synthesis.findings_reviewed.map((item) => {
                      const finding = findings.find(
                        (candidate) => candidate.id === item.finding_id,
                      );
                      return (
                        <li
                          className="rounded-lg border border-border/70 bg-white p-3"
                          key={item.finding_id}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="text-sm font-semibold">
                              {finding?.title ?? `Finding ${item.finding_id}`}
                            </p>
                            <StatusBadge status={formatStatus(item.status)} />
                          </div>
                          <p className="mt-1 text-xs text-muted-foreground">
                            {item.assessment}
                          </p>
                          <p className="mt-2 break-all font-mono text-[11px] text-muted-foreground">
                            {item.finding_id}
                          </p>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ) : (
                <EmptyState
                  description="The workflow returned no findings reviewed."
                  icon={FileSearch}
                  title="No findings reviewed"
                />
              )}

              {synthesis.observations.length ? (
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-emerald-800">
                    Observations (workflow-asserted)
                  </h3>
                  <div className="space-y-2">
                    {synthesis.observations.map((claim, index) => (
                      <ClaimCard
                        claim={claim}
                        key={`${index}-${claim.statement}`}
                        title={`Observation ${index + 1}`}
                        tone="green"
                      />
                    ))}
                  </div>
                </section>
              ) : null}

              {synthesis.possible_explanations.length ? (
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-sky-800">
                    Possible explanations (not verified)
                  </h3>
                  <div className="space-y-2">
                    {synthesis.possible_explanations.map((claim, index) => (
                      <ClaimCard
                        claim={claim}
                        key={`${index}-${claim.statement}`}
                        title={`Possible explanation ${index + 1}`}
                      />
                    ))}
                  </div>
                </section>
              ) : null}

              {synthesis.unverified_hypotheses.length ? (
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-amber-800">
                    Unverified hypotheses
                  </h3>
                  <div className="space-y-2">
                    {synthesis.unverified_hypotheses.map((claim, index) => (
                      <ClaimCard
                        claim={claim}
                        key={`${index}-${claim.statement}`}
                        title={`Hypothesis ${index + 1}`}
                        tone="amber"
                      />
                    ))}
                  </div>
                </section>
              ) : null}

              {synthesis.evidence_examined.length ? (
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Evidence examined by workflow
                  </h3>
                  <ul className="space-y-2">
                    {synthesis.evidence_examined.map((item) => {
                      const storedEvidence = evidenceById.get(item.evidence_id);
                      return (
                        <li
                          className="rounded-lg border border-border/70 bg-white p-3"
                          key={item.evidence_id}
                        >
                          <p className="text-sm">{item.relevance}</p>
                          <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
                            Evidence {item.evidence_id}
                          </p>
                          {storedEvidence ? (
                            <p className="mt-1 text-xs text-muted-foreground">
                              Stored source: {storedEvidence.source_entity_type}{" "}
                              · {storedEvidence.source_entity_id}
                              {storedEvidence.page_number !== null
                                ? ` · PDF page ${storedEvidence.page_number}`
                                : ""}
                              {storedEvidence.source_row_number !== null
                                ? ` · CSV row ${storedEvidence.source_row_number}`
                                : ""}
                            </p>
                          ) : (
                            <p className="mt-1 text-xs text-amber-800">
                              This ID was cited by the persisted synthesis but
                              is not present in the linked finding evidence
                              returned by the API.
                            </p>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ) : null}

              {synthesis.unresolved_questions.length ? (
                <StringList
                  title="Unresolved questions"
                  items={synthesis.unresolved_questions}
                  icon={<CircleHelp aria-hidden="true" className="size-4" />}
                />
              ) : null}
              {synthesis.recommended_human_review_actions.length ? (
                <StringList
                  title="Recommended human review actions"
                  items={synthesis.recommended_human_review_actions}
                />
              ) : null}
              {synthesis.limitations.length ? (
                <StringList title="Workflow limitations" items={synthesis.limitations} />
              ) : null}
            </CardContent>
          </Card>
        </>
      ) : canGenerateInvestigationReport(investigation.status) ? (
        <EmptyState
          description="The backend returned no persisted synthesis. No financial conclusion should be inferred."
          icon={CircleHelp}
          title="No synthesis available"
        />
      ) : null}

      <InvestigationReportPanel
        investigationId={investigation.id}
        investigationStatus={investigation.status}
      />

      <Card className="rounded-xl border-border/80 py-0 shadow-xs">
        <CardHeader className="px-5 pt-5 pb-2 sm:px-6">
          <CardTitle className="text-[15px]">Related findings and evidence</CardTitle>
          <CardDescription className="mt-1">
            Finding metadata and evidence are retrieved from the findings API;
            source records remain unchanged by the investigation.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 p-5 pt-2 sm:px-6">
          {findings.length ? (
            findings.map((finding) => (
              <article
                className="rounded-lg border border-border/70 bg-white p-4"
                key={finding.id}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">{finding.title}</h3>
                  <div className="flex flex-wrap gap-2">
                    <StatusBadge status={finding.severity} />
                    <StatusBadge status={formatStatus(finding.status)} />
                  </div>
                </div>
                <p className="mt-1 text-sm text-muted-foreground">
                  {finding.description}
                </p>
                <dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2">
                  {finding.invoice_id ? (
                    <div>
                      <dt className="text-muted-foreground">Invoice ID</dt>
                      <dd className="mt-0.5 break-all font-mono">
                        {finding.invoice_id}
                      </dd>
                    </div>
                  ) : null}
                  {finding.bank_transaction_id ? (
                    <div>
                      <dt className="text-muted-foreground">
                        Bank transaction ID
                      </dt>
                      <dd className="mt-0.5 break-all font-mono">
                        {finding.bank_transaction_id}
                      </dd>
                    </div>
                  ) : null}
                  {finding.vendor_id ? (
                    <div>
                      <dt className="text-muted-foreground">Vendor ID</dt>
                      <dd className="mt-0.5 break-all font-mono">
                        {finding.vendor_id}
                      </dd>
                    </div>
                  ) : null}
                </dl>
                {finding.evidence.length ? (
                  <ul className="mt-3 space-y-2 border-t border-border/60 pt-3">
                    {finding.evidence.map((item) => (
                      <li
                        className="rounded-md bg-slate-50 p-3 text-xs"
                        key={item.id}
                      >
                        <p className="font-medium">
                          {formatStatus(item.evidence_type)} · {item.description}
                        </p>
                        <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
                          {item.source_entity_type} {item.source_entity_id}
                          {item.source_document_id
                            ? ` · document ${item.source_document_id}`
                            : ""}
                          {item.page_number !== null
                            ? ` · PDF page ${item.page_number}`
                            : ""}
                          {item.source_row_number !== null
                            ? ` · CSV row ${item.source_row_number}`
                            : ""}
                        </p>
                        {item.source_field ? (
                          <p className="mt-1 text-muted-foreground">
                            Source field: {item.source_field}
                          </p>
                        ) : null}
                        {item.quoted_text ? (
                          <blockquote className="mt-2 border-l-2 border-slate-300 pl-2 text-muted-foreground">
                            {item.quoted_text}
                          </blockquote>
                        ) : null}
                        {item.expected_value !== null ||
                        item.observed_value !== null ? (
                          <p className="mt-2 text-muted-foreground">
                            {item.expected_value !== null
                              ? `Expected: ${item.expected_value}`
                              : ""}
                            {item.expected_value !== null &&
                            item.observed_value !== null
                              ? " · "
                              : ""}
                            {item.observed_value !== null
                              ? `Observed: ${item.observed_value}`
                              : ""}
                          </p>
                        ) : null}
                        <p className="mt-1 break-all font-mono text-[10px] text-slate-500">
                          Evidence ID {item.id}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-3 text-xs text-amber-800">
                    No linked evidence records were returned for this finding.
                  </p>
                )}
              </article>
            ))
          ) : investigation.related_finding_ids.length === 0 ? (
            <EmptyState
              description="No finding IDs are associated with this investigation."
              icon={FileSearch}
              title="No related findings"
            />
          ) : null}

          {unavailableFindingIds.length ? (
            <div
              aria-live="polite"
              className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
              role="status"
            >
              Could not load {unavailableFindingIds.length} related finding
              {unavailableFindingIds.length === 1 ? "" : "s"} from the findings
              API. Their stored IDs:{" "}
              <span className="break-all font-mono">
                {unavailableFindingIds.join(", ")}
              </span>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}

function StringList({
  title,
  items,
  icon,
}: {
  title: string;
  items: string[];
  icon?: React.ReactNode;
}) {
  return (
    <section>
      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        {icon}
        {title}
      </h3>
      <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-700">
        {items.map((item, index) => (
          <li key={`${index}-${item}`}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

export function InvestigationDetail({
  investigationId,
}: {
  investigationId: string;
}) {
  const [investigation, setInvestigation] = useState<Investigation | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [unavailableFindingIds, setUnavailableFindingIds] = useState<string[]>(
    [],
  );
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorInvestigationId, setErrorInvestigationId] = useState<
    string | null
  >(null);
  const [loadedInvestigationId, setLoadedInvestigationId] = useState<
    string | null
  >(null);
  const [retryCount, setRetryCount] = useState(0);
  const [isRetryingInvestigation, setIsRetryingInvestigation] = useState(false);
  const [retryInvestigationError, setRetryInvestigationError] = useState<
    string | null
  >(null);
  const retryInFlightRef = useRef(false);

  async function handleRetryExistingInvestigation() {
    if (retryInFlightRef.current || isRetryingInvestigation) return;
    retryInFlightRef.current = true;
    setIsRetryingInvestigation(true);
    setRetryInvestigationError(null);
    try {
      const updated = await retryInvestigation(investigationId);
      setInvestigation(updated);
      setRetryCount((current) => current + 1);
    } catch (retryErr) {
      setRetryInvestigationError(
        retryErr instanceof Error
          ? retryErr.message
          : "Could not retry this investigation.",
      );
    } finally {
      retryInFlightRef.current = false;
      setIsRetryingInvestigation(false);
    }
  }

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const result = await getInvestigation(investigationId);
        const findingResults = await Promise.allSettled(
          result.related_finding_ids.map((id) => getFinding(id)),
        );
        const loaded: Finding[] = [];
        const unavailable: string[] = [];
        findingResults.forEach((findingResult, index) => {
          if (findingResult.status === "fulfilled") {
            loaded.push(findingResult.value);
          } else {
            unavailable.push(result.related_finding_ids[index]);
          }
        });
        if (!active) return;
        setInvestigation(result);
        setFindings(loaded);
        setUnavailableFindingIds(unavailable);
        setLoadedInvestigationId(investigationId);
      } catch (loadError) {
        if (!active) return;
        setErrorInvestigationId(investigationId);
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Investigation details could not be loaded.",
        );
      } finally {
        if (active) setIsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [investigationId, retryCount]);

  const currentError =
    errorInvestigationId === investigationId ? error : null;
  const loadingCurrentInvestigation =
    isLoading ||
    (!currentError && loadedInvestigationId !== investigationId);

  return (
    <DashboardShell>
      <PageHeading
        title="Investigation details"
        description="Review the persisted workflow result, linked findings, execution metadata, and source evidence."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={loadingCurrentInvestigation}
              onClick={() => {
                setError(null);
                setErrorInvestigationId(null);
                setIsLoading(true);
                setRetryCount((current) => current + 1);
              }}
              variant="outline"
            >
              <RefreshCw
                aria-hidden="true"
                className={loadingCurrentInvestigation ? "animate-spin" : ""}
              />
              Refresh status
            </Button>
            <Link
              className={buttonVariants({ variant: "outline" })}
              href="/investigations"
            >
              <ArrowLeft aria-hidden="true" />
              All investigations
            </Link>
          </div>
        }
      />
      {loadingCurrentInvestigation ? (
        <div
          aria-label="Loading investigation"
          aria-live="polite"
          className="h-64 animate-pulse rounded-xl bg-muted"
          role="status"
        >
          <span className="sr-only">Loading investigation</span>
        </div>
      ) : currentError ? (
        <div className="space-y-3">
          <div
            aria-live="polite"
            className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
            role="alert"
          >
            {currentError}
          </div>
          <Button
            onClick={() => {
              setError(null);
              setErrorInvestigationId(null);
              setIsLoading(true);
              setRetryCount((current) => current + 1);
            }}
            variant="outline"
          >
            <RefreshCw aria-hidden="true" />
            Retry
          </Button>
        </div>
      ) : investigation ? (
        <InvestigationContent
          findings={findings}
          investigation={investigation}
          isRetrying={isRetryingInvestigation}
          onRetryInvestigation={() => void handleRetryExistingInvestigation()}
          retryError={retryInvestigationError}
          unavailableFindingIds={unavailableFindingIds}
        />
      ) : null}
    </DashboardShell>
  );
}
