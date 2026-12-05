"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  Cpu,
  Database,
  FileCog,
  Info,
  RefreshCw,
  Server,
} from "lucide-react";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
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
  getApiHealth,
  getDatabaseHealth,
  getRuntimeSettings,
  type DatabaseHealthResponse,
  type HealthCheckResponse,
  type RuntimeSettings,
} from "@/lib/api-client";

export type EndpointState<T> =
  | { status: "ready"; data: T }
  | { status: "error"; message: string };

export interface SettingsViewState {
  apiHealth: EndpointState<HealthCheckResponse> | null;
  dbHealth: EndpointState<DatabaseHealthResponse> | null;
  runtimeSettings: EndpointState<RuntimeSettings> | null;
}

function getErrorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

function formatUploadSize(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "Unavailable";
  const mib = bytes / (1024 * 1024);
  if (Number.isInteger(mib)) {
    return `${mib} MiB (${bytes.toLocaleString()} bytes)`;
  }
  return `${mib.toFixed(1)} MiB (${bytes.toLocaleString()} bytes)`;
}

function formatDocumentType(docType: string) {
  if (docType === "invoice_pdf") return "Supplier invoice PDF (.pdf)";
  if (docType === "bank_statement_csv") return "Bank statement CSV (.csv)";
  return docType;
}

function SettingRow({
  label,
  value,
  badge,
  helper,
}: {
  label: string;
  value?: string;
  badge?: string;
  helper?: string;
}) {
  return (
    <div className="flex flex-col gap-1.5 border-t border-border/60 py-3 first:border-t-0 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <div className="min-w-0">
        <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
        {helper ? (
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
            {helper}
          </p>
        ) : null}
      </div>
      <dd className="flex shrink-0 flex-wrap items-center gap-2 text-sm font-medium text-foreground sm:text-right">
        {value ? <span className="break-all">{value}</span> : null}
        {badge ? <StatusBadge status={badge} /> : null}
      </dd>
    </div>
  );
}

function LoadingSettingsCards() {
  return (
    <div
      aria-label="Loading runtime settings"
      aria-live="polite"
      className="grid animate-pulse gap-6 lg:grid-cols-2"
      role="status"
    >
      <span className="sr-only">Loading runtime settings</span>
      {[0, 1, 2, 3].map((item) => (
        <div className="h-64 rounded-xl bg-muted" key={item} />
      ))}
    </div>
  );
}

export function SettingsContent({
  state,
  onRetry,
}: {
  state: SettingsViewState;
  onRetry?: () => void;
}) {
  const settings =
    state.runtimeSettings?.status === "ready"
      ? state.runtimeSettings.data
      : null;
  const settingsError =
    state.runtimeSettings?.status === "error"
      ? state.runtimeSettings.message
      : null;

  const apiConnected =
    state.apiHealth?.status === "ready" &&
    state.apiHealth.data.status === "ok";
  const dbConnected =
    state.dbHealth?.status === "ready" &&
    state.dbHealth.data.database === "ok";

  const apiError =
    state.apiHealth?.status === "error" ? state.apiHealth.message : null;
  const dbError =
    state.dbHealth?.status === "error" ? state.dbHealth.message : null;

  return (
    <div className="space-y-6">
      {settingsError || apiError || dbError ? (
        <div
          aria-live="polite"
          className="flex flex-col gap-3 rounded-xl border border-rose-200 bg-rose-50/80 p-4 text-sm text-rose-900 sm:flex-row sm:items-center sm:justify-between"
          role="alert"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              aria-hidden="true"
              className="mt-0.5 size-4 shrink-0"
            />
            <div>
              <p className="font-semibold">
                Some backend diagnostics could not be loaded.
              </p>
              <p className="mt-0.5 text-xs">
                {settingsError ?? dbError ?? apiError}
              </p>
            </div>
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
      ) : null}

      <div className="flex items-start gap-3 rounded-xl border border-emerald-200/80 bg-emerald-50/60 p-4 text-sm text-emerald-950">
        <Info aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        <p className="text-xs leading-relaxed sm:text-sm">
          Runtime settings are read-only values reported by the backend API.
          API keys and credentials are configured on the server and are never
          exposed or editable from the browser.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-50 text-primary">
                  <Server aria-hidden="true" className="size-4" />
                </span>
                <div>
                  <CardTitle className="text-[15px]">General</CardTitle>
                  <CardDescription className="mt-0.5">
                    Application identity and live backend API health.
                  </CardDescription>
                </div>
              </div>
              <StatusBadge
                status={
                  state.apiHealth === null
                    ? "Unavailable"
                    : apiConnected
                      ? "Connected"
                      : "Unavailable"
                }
              />
            </div>
          </CardHeader>
          <CardContent className="p-5 sm:p-6">
            <dl>
              <SettingRow
                label="Application name"
                value={settings?.general.application_name ?? "LedgerLens"}
              />
              <SettingRow
                badge={
                  settings?.general.application_version
                    ? undefined
                    : "Unavailable"
                }
                label="Application version"
                value={settings?.general.application_version}
              />
              <SettingRow
                badge={
                  settings?.general.environment ? undefined : "Not configured"
                }
                helper={
                  settings?.general.environment
                    ? undefined
                    : "Runtime environment label is not defined in backend Settings."
                }
                label="Environment"
                value={settings?.general.environment ?? undefined}
              />
              <SettingRow
                badge={apiConnected ? "Connected" : "Unavailable"}
                helper={apiError ?? "Verified via GET /api/v1/health."}
                label="Backend API connectivity"
              />
            </dl>
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-50 text-primary">
                  <Cpu aria-hidden="true" className="size-4" />
                </span>
                <div>
                  <CardTitle className="text-[15px]">
                    AI Configuration
                  </CardTitle>
                  <CardDescription className="mt-0.5">
                    Structured extraction and investigation model settings.
                  </CardDescription>
                </div>
              </div>
              <StatusBadge
                status={
                  !settings
                    ? "Unavailable"
                    : settings.ai.api_key_configured
                      ? "Configured"
                      : "Not configured"
                }
              />
            </div>
          </CardHeader>
          <CardContent className="p-5 sm:p-6">
            {settings ? (
              <dl>
                <SettingRow
                  label="AI provider"
                  value={settings.ai.provider}
                />
                <SettingRow
                  badge={
                    settings.ai.api_key_configured
                      ? "Configured"
                      : "Not configured"
                  }
                  helper={
                    settings.ai.api_key_configured
                      ? "Server credential present; secret value is never exposed."
                      : "Set GEMINI_API_KEY in backend environment to enable AI structuring and investigations."
                  }
                  label="Gemini API key"
                />
                <SettingRow
                  label="Extraction model"
                  value={settings.ai.extraction_model}
                />
                <SettingRow
                  label="Investigation model"
                  value={settings.ai.investigation_model}
                />
                <SettingRow
                  label="Request timeouts"
                  value={`Extraction ${settings.ai.gemini_timeout_seconds}s · Investigation ${settings.ai.investigation_timeout_seconds}s`}
                />
                <SettingRow
                  label="Invoice prompt version"
                  value={settings.ai.invoice_extraction_prompt_version}
                />
              </dl>
            ) : (
              <p className="text-sm text-muted-foreground">
                AI configuration is unavailable while the backend settings
                endpoint cannot be reached.
              </p>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-50 text-primary">
                  <FileCog aria-hidden="true" className="size-4" />
                </span>
                <div>
                  <CardTitle className="text-[15px]">
                    Processing Configuration
                  </CardTitle>
                  <CardDescription className="mt-0.5">
                    Ingestion validation limits, PDF/CSV capabilities, and workflow bounds.
                  </CardDescription>
                </div>
              </div>
              <StatusBadge
                status={settings ? "Available" : "Unavailable"}
              />
            </div>
          </CardHeader>
          <CardContent className="p-5 sm:p-6">
            {settings ? (
              <dl>
                <SettingRow
                  label="Supported document formats"
                  value={settings.processing.supported_document_types
                    .map(formatDocumentType)
                    .join(" · ")}
                />
                <SettingRow
                  label="Maximum upload size"
                  value={formatUploadSize(
                    settings.processing.max_upload_size_bytes,
                  )}
                />
                <SettingRow
                  badge={
                    settings.processing.pdf_text_extraction_available
                      ? "Available"
                      : "Unavailable"
                  }
                  helper="Selectable text extraction via PyMuPDF."
                  label="PDF text extraction"
                />
                <SettingRow
                  badge={
                    settings.processing.ocr_available
                      ? "Available"
                      : "Not configured"
                  }
                  helper={
                    settings.processing.ocr_available
                      ? undefined
                      : "Scanned PDFs without selectable text are marked OCR required."
                  }
                  label="OCR processing"
                />
                <SettingRow
                  badge={
                    settings.processing.ai_extraction_enabled
                      ? "Configured"
                      : "Not configured"
                  }
                  label="AI invoice structuring"
                />
                <SettingRow
                  label="Monetary tolerance"
                  value={settings.processing.invoice_total_tolerance}
                />
                <SettingRow
                  label="Investigation bounds"
                  value={`Max ${settings.processing.investigation_max_findings} findings · ${settings.processing.investigation_max_tool_calls} tool calls`}
                />
              </dl>
            ) : (
              <p className="text-sm text-muted-foreground">
                Processing configuration is unavailable while the backend
                settings endpoint cannot be reached.
              </p>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-50 text-primary">
                  <Database aria-hidden="true" className="size-4" />
                </span>
                <div>
                  <CardTitle className="text-[15px]">
                    Data &amp; Storage
                  </CardTitle>
                  <CardDescription className="mt-0.5">
                    PostgreSQL connectivity and document persistence status.
                  </CardDescription>
                </div>
              </div>
              <StatusBadge
                status={dbConnected ? "Connected" : "Unavailable"}
              />
            </div>
          </CardHeader>
          <CardContent className="p-5 sm:p-6">
            <dl>
              <SettingRow
                badge={dbConnected ? "Connected" : "Unavailable"}
                helper={dbError ?? "Verified via GET /api/v1/health/db."}
                label="Database connectivity"
              />
              <SettingRow
                badge={
                  !settings
                    ? "Unavailable"
                    : settings.storage.upload_storage_configured
                      ? "Configured"
                      : "Not configured"
                }
                helper={
                  settings
                    ? "Filesystem paths and credentials remain server-side."
                    : undefined
                }
                label="Document storage"
                value={settings?.storage.storage_backend}
              />
              <SettingRow
                badge={
                  settings?.storage.data_retention_policy
                    ? "Configured"
                    : "Not configured"
                }
                helper={
                  settings?.storage.data_retention_policy
                    ? undefined
                    : "No automated purge or retention schedule is configured; source records are preserved."
                }
                label="Data retention policy"
                value={settings?.storage.data_retention_policy ?? undefined}
              />
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

async function fetchSettingsViewState(): Promise<SettingsViewState> {
  const [apiResult, dbResult, settingsResult] = await Promise.allSettled([
    getApiHealth(),
    getDatabaseHealth(),
    getRuntimeSettings(),
  ]);

  return {
    apiHealth:
      apiResult.status === "fulfilled"
        ? { status: "ready", data: apiResult.value }
        : {
            status: "error",
            message: getErrorMessage(
              apiResult.reason,
              "API health check unavailable.",
            ),
          },
    dbHealth:
      dbResult.status === "fulfilled"
        ? { status: "ready", data: dbResult.value }
        : {
            status: "error",
            message: getErrorMessage(
              dbResult.reason,
              "Database health check unavailable.",
            ),
          },
    runtimeSettings:
      settingsResult.status === "fulfilled"
        ? { status: "ready", data: settingsResult.value }
        : {
            status: "error",
            message: getErrorMessage(
              settingsResult.reason,
              "Runtime configuration endpoint unavailable.",
            ),
          },
  };
}

export function SettingsDashboard() {
  const [state, setState] = useState<SettingsViewState>({
    apiHealth: null,
    dbHealth: null,
    runtimeSettings: null,
  });
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    let active = true;
    void fetchSettingsViewState().then((nextState) => {
      if (!active) return;
      setState(nextState);
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  async function refreshSettings() {
    setIsLoading(true);
    const nextState = await fetchSettingsViewState();
    setState(nextState);
    setIsLoading(false);
  }

  return (
    <DashboardShell>
      <PageHeading
        actions={
          <Button
            disabled={isLoading}
            onClick={() => void refreshSettings()}
            type="button"
            variant="outline"
          >
            <RefreshCw
              aria-hidden="true"
              className={isLoading ? "animate-spin" : ""}
            />
            {isLoading ? "Refreshing…" : "Refresh status"}
          </Button>
        }
        description="Inspect backend connectivity, read-only AI configuration, document processing limits, and storage status."
        eyebrow="System configuration"
        title="Settings"
      />
      {isLoading &&
      state.apiHealth === null &&
      state.dbHealth === null &&
      state.runtimeSettings === null ? (
        <LoadingSettingsCards />
      ) : (
        <SettingsContent
          onRetry={() => void refreshSettings()}
          state={state}
        />
      )}
    </DashboardShell>
  );
}
