import { CheckCircle2, LoaderCircle } from "lucide-react";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import type {
  DocumentExtractionMetadata,
  DocumentMetadata,
  DocumentNormalizationResult,
} from "@/lib/api-client";

export interface NormalizeActionState {
  canNormalize: boolean;
  reason: string | null;
}

export function getNormalizeActionState(
  document: Pick<DocumentMetadata, "processing_status">,
  latestExtraction: Pick<DocumentExtractionMetadata, "extraction_status"> | undefined,
  isCheckingExtraction = false,
): NormalizeActionState {
  if (document.processing_status === "uploaded") {
    return {
      canNormalize: false,
      reason: "Extract text before normalizing.",
    };
  }
  if (document.processing_status === "queued") {
    return {
      canNormalize: false,
      reason: "Document is queued; extraction must complete before normalizing.",
    };
  }
  if (document.processing_status === "processing") {
    return {
      canNormalize: false,
      reason: "Wait for document extraction to finish.",
    };
  }
  if (document.processing_status === "failed") {
    return {
      canNormalize: false,
      reason: "Extraction must succeed before normalizing.",
    };
  }
  if (document.processing_status !== "completed") {
    return {
      canNormalize: false,
      reason: "Document is not ready for normalization.",
    };
  }

  if (isCheckingExtraction && !latestExtraction) {
    return {
      canNormalize: false,
      reason: "Checking extraction status…",
    };
  }

  if (!latestExtraction) {
    return {
      canNormalize: false,
      reason: "A completed or partial extraction is required before normalizing.",
    };
  }

  if (
    latestExtraction.extraction_status !== "completed" &&
    latestExtraction.extraction_status !== "partial"
  ) {
    return {
      canNormalize: false,
      reason: "Extraction must be completed or partial before normalizing.",
    };
  }

  return { canNormalize: true, reason: null };
}

export function getNormalizationStatusBadge(
  result: DocumentNormalizationResult | undefined,
  isPersistedNormalized: boolean,
): "Normalized" | "Already normalized" | "Skipped" | null {
  if (result) {
    if (result.created_count > 0) return "Normalized";
    if (result.existing_count > 0) return "Already normalized";
    return "Skipped";
  }
  if (isPersistedNormalized) {
    return "Already normalized";
  }
  return null;
}

export interface DocumentNormalizeActionProps {
  document: Pick<DocumentMetadata, "id" | "processing_status">;
  latestExtraction:
    | Pick<DocumentExtractionMetadata, "id" | "extraction_status" | "extraction_version">
    | undefined;
  isCheckingExtraction?: boolean;
  isNormalizing?: boolean;
  isBusy?: boolean;
  normalizationResult?: DocumentNormalizationResult;
  normalizationError?: string;
  isPersistedNormalized?: boolean;
  onNormalize: (documentId: string) => void;
}

export function DocumentNormalizeAction({
  document,
  latestExtraction,
  isCheckingExtraction = false,
  isNormalizing = false,
  isBusy = false,
  normalizationResult,
  normalizationError,
  isPersistedNormalized = false,
  onNormalize,
}: DocumentNormalizeActionProps) {
  const normalizeState = getNormalizeActionState(
    document,
    latestExtraction,
    isCheckingExtraction,
  );
  const badgeLabel = getNormalizationStatusBadge(
    normalizationResult,
    isPersistedNormalized,
  );
  const disabled = !normalizeState.canNormalize || isNormalizing || isBusy;

  return (
    <>
      <Button
        aria-disabled={disabled}
        disabled={disabled}
        onClick={() => onNormalize(document.id)}
        size="sm"
        title={normalizeState.reason ?? "Convert extracted fields into canonical records"}
        type="button"
        variant="secondary"
      >
        {isNormalizing ? (
          <LoaderCircle aria-hidden="true" className="animate-spin" />
        ) : (
          <CheckCircle2 aria-hidden="true" />
        )}
        {isNormalizing ? "Normalizing…" : "Normalize"}
      </Button>

      {!normalizeState.canNormalize && normalizeState.reason ? (
        <span className="max-w-[200px] text-[11px] text-muted-foreground">
          {normalizeState.reason}
        </span>
      ) : null}

      {badgeLabel ? (
        <div className="max-w-[220px] space-y-1 text-xs">
          <StatusBadge status={badgeLabel} />
          {normalizationResult ? (
            <>
              <p className="text-muted-foreground">
                v{normalizationResult.extraction_version} ·{" "}
                {normalizationResult.created_count} created,{" "}
                {normalizationResult.existing_count} existing,{" "}
                {normalizationResult.skipped_count} skipped
              </p>
              {normalizationResult.results.some(
                (row) => row.duplicate_invoice_ids.length > 0,
              ) ? (
                <p className="text-amber-800">
                  Duplicate invoice number detected; flagged for review.
                </p>
              ) : null}
              {normalizationResult.results
                .flatMap((row) => row.errors)
                .slice(0, 2)
                .map((err, index) => (
                  <p className="text-rose-700" key={index}>
                    {err}
                  </p>
                ))}
            </>
          ) : latestExtraction ? (
            <p className="text-muted-foreground">
              Canonical records stored for version{" "}
              {latestExtraction.extraction_version}.
            </p>
          ) : null}
        </div>
      ) : null}

      {normalizationError ? (
        <p className="max-w-[220px] text-xs text-rose-700" role="alert">
          {normalizationError}
        </p>
      ) : null}
    </>
  );
}
