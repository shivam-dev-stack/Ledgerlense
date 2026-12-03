"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  FileSearch,
  LoaderCircle,
  Plus,
  RefreshCw,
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
  createInvestigation,
  getFindings,
  getInvestigations,
  type Finding,
  type Investigation,
  type InvestigationStatus,
} from "@/lib/api-client";
import { getInvestigationStatusPresentation } from "@/lib/investigation-status.ts";

const PAGE_SIZE = 20;
const FINDING_CHOICE_LIMIT = 100;
const MAX_FINDING_IDS = 50;

const INVESTIGATION_STATUSES: InvestigationStatus[] = [
  "running",
  "completed_with_evidence",
  "completed_insufficient_evidence",
  "partially_investigated",
  "completed",
  "failed",
];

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

function requestError(error: unknown) {
  return error instanceof Error
    ? error.message
    : "The investigation request could not be completed.";
}

function metadataCount(metadata: Record<string, unknown>, key: string) {
  const value = metadata[key];
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : null;
}

function InvestigationRow({ investigation }: { investigation: Investigation }) {
  const statusPresentation = getInvestigationStatusPresentation(
    investigation.status,
  );
  const toolCallCount = metadataCount(
    investigation.execution_metadata,
    "tool_call_count",
  );
  const evidenceCount = metadataCount(
    investigation.execution_metadata,
    "evidence_count",
  );
  return (
    <li>
      <Link
        className="flex flex-col gap-3 px-5 py-4 transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-ring sm:flex-row sm:items-start sm:justify-between sm:px-6"
        href={`/investigations/${encodeURIComponent(investigation.id)}`}
      >
        <span className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
            <SearchCheck aria-hidden="true" className="size-[18px]" />
          </span>
          <span className="min-w-0">
            <span className="block whitespace-pre-wrap text-sm font-semibold text-foreground">
              {investigation.user_question}
            </span>
            <span className="mt-1 block break-all font-mono text-[11px] text-muted-foreground">
              {investigation.id}
            </span>
            <span className="mt-1 block text-xs text-muted-foreground">
              Started {formatDate(investigation.started_at)}
              {investigation.completed_at
                ? ` · Completed ${formatDate(investigation.completed_at)}`
                : ""}
            </span>
            <span className="mt-2 block text-xs text-muted-foreground">
              {investigation.related_finding_ids.length} related{" "}
              {investigation.related_finding_ids.length === 1
                ? "finding"
                : "findings"}
              {" · "}
              {investigation.model_name} · {investigation.workflow_version}
            </span>
            <span className="mt-1 block text-xs text-muted-foreground">
              {toolCallCount !== null
                ? `${toolCallCount} tool calls`
                : "Tool count unavailable"}
              {" · "}
              {evidenceCount !== null
                ? `${evidenceCount} evidence records retrieved`
                : "Evidence count unavailable"}
            </span>
            <span className="sr-only">{statusPresentation.description}</span>
            {investigation.final_report?.summary.statement ? (
              <span className="mt-2 line-clamp-2 block text-xs leading-relaxed text-slate-700">
                {investigation.final_report.summary.statement}
              </span>
            ) : null}
          </span>
        </span>
        <StatusBadge
          className="ml-12 w-fit shrink-0 sm:ml-0"
          status={statusPresentation.label}
        />
      </Link>
    </li>
  );
}

export default function InvestigationsPage() {
  const router = useRouter();
  const [investigations, setInvestigations] = useState<Investigation[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [status, setStatus] = useState<InvestigationStatus | "">("");
  const [isLoading, setIsLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [question, setQuestion] = useState("");
  const [selectFindings, setSelectFindings] = useState(false);
  const [findingChoices, setFindingChoices] = useState<Finding[]>([]);
  const [findingChoiceTotals, setFindingChoiceTotals] = useState({
    open: 0,
    underReview: 0,
  });
  const [selectedFindingIds, setSelectedFindingIds] = useState<string[]>([]);
  const [isLoadingChoices, setIsLoadingChoices] = useState(false);
  const [choiceError, setChoiceError] = useState<string | null>(null);
  const [choicesLoaded, setChoicesLoaded] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const lastListRequestRef = useRef<string | null>(null);
  const queryKey = `${status}|${page}`;

  const loadInvestigations = useCallback(async () => {
    setIsLoading(true);
    setListError(null);
    try {
      const response = await getInvestigations({
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        ...(status ? { status } : {}),
      });
      setInvestigations(response.items);
      setTotal(response.total);
    } catch (error) {
      setListError(requestError(error));
    } finally {
      setIsLoading(false);
    }
  }, [page, status]);

  useEffect(() => {
    if (lastListRequestRef.current === queryKey) return;
    lastListRequestRef.current = queryKey;
    void loadInvestigations();
  }, [loadInvestigations, queryKey]);

  async function loadFindingChoices() {
    setIsLoadingChoices(true);
    setChoiceError(null);
    try {
      const [open, underReview] = await Promise.all([
        getFindings({
          status: "open",
          limit: FINDING_CHOICE_LIMIT,
          offset: 0,
        }),
        getFindings({
          status: "under_review",
          limit: FINDING_CHOICE_LIMIT,
          offset: 0,
        }),
      ]);
      const combined = [...open.items, ...underReview.items];
      setFindingChoices(combined);
      setFindingChoiceTotals({
        open: open.total,
        underReview: underReview.total,
      });
      const availableIds = new Set(combined.map((finding) => finding.id));
      setSelectedFindingIds((current) =>
        current.filter((id) => availableIds.has(id)),
      );
      setChoicesLoaded(true);
    } catch (error) {
      setChoiceError(requestError(error));
    } finally {
      setIsLoadingChoices(false);
    }
  }

  async function submitInvestigation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedQuestion = question.trim();
    if (!normalizedQuestion) {
      setCreateError("Enter an investigation question.");
      return;
    }
    if (normalizedQuestion.length > 4000) {
      setCreateError("The investigation question must be at most 4,000 characters.");
      return;
    }
    if (selectFindings && selectedFindingIds.length === 0) {
      setCreateError("Select at least one finding or let the workflow choose findings.");
      return;
    }
    if (selectedFindingIds.length > MAX_FINDING_IDS) {
      setCreateError("Select no more than 50 findings.");
      return;
    }

    setIsCreating(true);
    setCreateError(null);
    try {
      const investigation = await createInvestigation({
        user_question: normalizedQuestion,
        ...(selectFindings ? { finding_ids: selectedFindingIds } : {}),
      });
      router.push(
        `/investigations/${encodeURIComponent(investigation.id)}`,
      );
    } catch (error) {
      setCreateError(requestError(error));
    } finally {
      setIsCreating(false);
    }
  }

  function toggleFinding(findingId: string) {
    setSelectedFindingIds((current) =>
      current.includes(findingId)
        ? current.filter((id) => id !== findingId)
        : current.length < MAX_FINDING_IDS
          ? [...current, findingId]
          : current,
    );
    setCreateError(null);
  }

  return (
    <DashboardShell>
      <PageHeading
        description="Start a bounded investigation of existing findings and review the persisted evidence-backed workflow result."
        title="Investigations"
        actions={
          <Button
            disabled={isCreating}
            onClick={() => {
              setShowCreateForm((current) => !current);
              setCreateError(null);
            }}
          >
            {showCreateForm ? (
              <X aria-hidden="true" />
            ) : (
              <Plus aria-hidden="true" />
            )}
            {showCreateForm ? "Close form" : "New investigation"}
          </Button>
        }
      />

      <div className="space-y-5">
        {showCreateForm ? (
          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="px-5 pt-5 pb-2 sm:px-6">
              <CardTitle className="text-[15px]">
                Start an investigation
              </CardTitle>
              <CardDescription className="mt-1">
                The backend executes this workflow synchronously. It may take
                time while the configured model and read-only tools run; the
                UI waits for the actual result and does not simulate progress.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 pt-3 sm:px-6 sm:pb-6">
              <form className="space-y-4" onSubmit={submitInvestigation}>
                <label className="block text-sm font-medium">
                  What should the workflow investigate?
                  <textarea
                    className="mt-1.5 min-h-28 w-full resize-y rounded-md border border-input bg-white px-3 py-2 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    maxLength={4000}
                    onChange={(event) => {
                      setQuestion(event.target.value);
                      setCreateError(null);
                    }}
                    placeholder="For example: Review the evidence and explain why this payment discrepancy needs attention."
                    required
                    value={question}
                  />
                  <span className="mt-1 block text-right text-xs font-normal text-muted-foreground">
                    {question.length.toLocaleString()} / 4,000
                  </span>
                </label>

                <fieldset className="rounded-lg border border-border/70 p-4">
                  <legend className="px-1 text-sm font-medium">
                    Findings to include (optional)
                  </legend>
                  <label className="flex items-start gap-2 text-sm">
                    <input
                      checked={selectFindings}
                      className="mt-0.5 size-4 accent-emerald-700"
                      onChange={(event) => {
                        const checked = event.target.checked;
                        setSelectFindings(checked);
                        setCreateError(null);
                        if (checked && !choicesLoaded) {
                          void loadFindingChoices();
                        }
                      }}
                      type="checkbox"
                    />
                    <span>
                      Select specific open or under-review findings
                      <span className="mt-0.5 block text-xs font-normal text-muted-foreground">
                        If left unchecked, the backend chooses recent open or
                        under-review findings within its configured limit.
                      </span>
                    </span>
                  </label>

                  {selectFindings ? (
                    <div className="mt-4">
                      {isLoadingChoices ? (
                        <div
                          aria-live="polite"
                          className="flex items-center gap-2 text-sm text-muted-foreground"
                          role="status"
                        >
                          <LoaderCircle
                            aria-hidden="true"
                            className="size-4 animate-spin"
                          />
                          Loading selectable findings…
                        </div>
                      ) : choiceError ? (
                        <div>
                          <p className="text-sm text-rose-800">{choiceError}</p>
                          <Button
                            className="mt-2"
                            onClick={() => void loadFindingChoices()}
                            size="sm"
                            type="button"
                            variant="outline"
                          >
                            <RefreshCw aria-hidden="true" />
                            Retry
                          </Button>
                        </div>
                      ) : findingChoices.length === 0 ? (
                        <EmptyState
                          description="No open or under-review findings are currently available to select. Uncheck this option to let the backend select its default finding set."
                          icon={FileSearch}
                          title="No selectable findings"
                        />
                      ) : (
                        <>
                          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                            <span>
                              {selectedFindingIds.length} selected · maximum 50
                            </span>
                            <span>
                              {findingChoiceTotals.open} open ·{" "}
                              {findingChoiceTotals.underReview} under review
                            </span>
                          </div>
                          {findingChoiceTotals.open > FINDING_CHOICE_LIMIT ||
                          findingChoiceTotals.underReview >
                            FINDING_CHOICE_LIMIT ? (
                            <p className="mb-2 text-xs text-amber-800">
                              Showing up to the 100 most recent findings per
                              status. The backend may enforce a lower configured
                              selection limit.
                            </p>
                          ) : null}
                          <ul className="max-h-72 space-y-1 overflow-y-auto rounded-md border border-border/60 p-2">
                            {findingChoices.map((finding) => (
                              <li key={finding.id}>
                                <label className="flex cursor-pointer items-start gap-2 rounded-md p-2 hover:bg-slate-50">
                                  <input
                                    checked={selectedFindingIds.includes(
                                      finding.id,
                                    )}
                                    className="mt-0.5 size-4 accent-emerald-700"
                                    disabled={
                                      isCreating ||
                                      (!selectedFindingIds.includes(
                                        finding.id,
                                      ) &&
                                        selectedFindingIds.length >=
                                          MAX_FINDING_IDS)
                                    }
                                    onChange={() => toggleFinding(finding.id)}
                                    type="checkbox"
                                  />
                                  <span className="min-w-0 flex-1">
                                    <span className="block text-sm font-medium">
                                      {finding.title}
                                    </span>
                                    <span className="mt-0.5 block truncate text-xs text-muted-foreground">
                                      {finding.description}
                                    </span>
                                    <span className="mt-1 flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                                      <span>{formatStatus(finding.status)}</span>
                                      <span>{formatStatus(finding.severity)}</span>
                                      <span className="font-mono">
                                        {finding.id}
                                      </span>
                                    </span>
                                  </span>
                                </label>
                              </li>
                            ))}
                          </ul>
                        </>
                      )}
                    </div>
                  ) : null}
                </fieldset>

                {createError ? (
                  <div
                    aria-live="assertive"
                    className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
                    role="alert"
                  >
                    <AlertCircle
                      aria-hidden="true"
                      className="mt-0.5 size-4 shrink-0"
                    />
                    {createError}
                  </div>
                ) : null}

                {isCreating ? (
                  <div
                    aria-live="polite"
                    className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 p-3 text-sm text-sky-950"
                    role="status"
                  >
                    <LoaderCircle
                      aria-hidden="true"
                      className="mt-0.5 size-4 shrink-0 animate-spin"
                    />
                    Waiting for synchronous backend execution. This may take
                    until the investigation and model calls complete.
                  </div>
                ) : null}

                <div className="flex flex-wrap gap-2">
                  <Button
                    disabled={
                      isCreating ||
                      !question.trim() ||
                      (selectFindings &&
                        (selectedFindingIds.length === 0 ||
                          isLoadingChoices ||
                          Boolean(choiceError)))
                    }
                    type="submit"
                  >
                    {isCreating ? (
                      <LoaderCircle
                        aria-hidden="true"
                        className="animate-spin"
                      />
                    ) : (
                      <SearchCheck aria-hidden="true" />
                    )}
                    {isCreating ? "Waiting for result…" : "Start investigation"}
                  </Button>
                  <Button
                    disabled={isCreating}
                    onClick={() => setShowCreateForm(false)}
                    type="button"
                    variant="outline"
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        ) : null}

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <CardTitle className="text-[15px]">Investigation history</CardTitle>
                <CardDescription className="mt-1">
                  {isLoading
                    ? "Loading stored investigations…"
                    : `${total.toLocaleString()} investigations`}
                </CardDescription>
              </div>
              <label className="text-xs font-medium text-muted-foreground">
                Status
                <select
                  className="mt-1 block h-9 min-w-40 rounded-md border border-input bg-white px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  onChange={(event) => {
                    setPage(0);
                    setStatus(
                      event.target.value as InvestigationStatus | "",
                    );
                  }}
                  value={status}
                >
                  <option value="">All statuses</option>
                  {INVESTIGATION_STATUSES.map((item) => (
                    <option key={item} value={item}>
                      {getInvestigationStatusPresentation(item).label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {listError ? (
              <div className="p-5 sm:p-6">
                <div
                  aria-live="polite"
                  className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
                  role="alert"
                >
                  {listError}
                </div>
                <Button
                  className="mt-3"
                  onClick={() => void loadInvestigations()}
                  variant="outline"
                >
                  <RefreshCw aria-hidden="true" />
                  Retry
                </Button>
              </div>
            ) : isLoading ? (
              <div
                aria-label="Loading investigations"
                aria-live="polite"
                className="space-y-3 p-5"
                role="status"
              >
                <span className="sr-only">Loading investigations</span>
                {[0, 1, 2].map((row) => (
                  <div
                    className="h-24 animate-pulse rounded-lg bg-muted"
                    key={row}
                  />
                ))}
              </div>
            ) : investigations.length === 0 ? (
              <div className="p-5 sm:p-6">
                <EmptyState
                  description={
                    status
                      ? `No investigations have status ${getInvestigationStatusPresentation(status).label}.`
                      : "Start an investigation to see its persisted status, findings, and workflow result here."
                  }
                  icon={SearchCheck}
                  title={
                    status
                      ? "No matching investigations"
                      : "No investigations yet"
                  }
                />
              </div>
            ) : (
              <>
                <ul className="divide-y divide-border/60">
                  {investigations.map((investigation) => (
                    <InvestigationRow
                      investigation={investigation}
                      key={investigation.id}
                    />
                  ))}
                </ul>
                <div className="flex flex-col gap-3 border-t border-border/60 px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                  <p className="text-xs text-muted-foreground">
                    Showing {page * PAGE_SIZE + 1}–
                    {Math.min((page + 1) * PAGE_SIZE, total)} of{" "}
                    {total.toLocaleString()} investigations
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
    </DashboardShell>
  );
}
