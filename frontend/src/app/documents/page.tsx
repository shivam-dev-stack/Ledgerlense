"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  FileUp,
  LoaderCircle,
  RefreshCw,
  Upload,
  X,
} from "lucide-react";
import {
  ApiError,
  extractDocument,
  getDocument,
  getDocumentExtractions,
  getDocuments,
  getInvoicesByDocument,
  getTransactionsByDocument,
  normalizeDocument,
  uploadDocument,
} from "@/lib/api-client";
import type {
  DocumentExtractionMetadata,
  DocumentMetadata,
  DocumentNormalizationResult,
  DocumentProcessingStatus,
} from "@/lib/api-client";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { EmptyState } from "@/components/dashboard/empty-state";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { DocumentNormalizeAction } from "@/components/documents/document-normalize-action";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

const PAGE_SIZE = 20;

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function formatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function documentTypeLabel(type: DocumentMetadata["document_type"]) {
  return type === "invoice_pdf" ? "Invoice PDF" : "Bank statement CSV";
}

function validateSelectedFile(file: File): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (extension !== "pdf" && extension !== "csv") {
    return "Only PDF invoices and CSV bank statements are supported.";
  }
  if (file.size === 0) {
    return "The selected file is empty. Choose a file with content.";
  }
  return null;
}

function describeUploadError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 413) {
      return "The file exceeds the server's configured upload size limit (10 MiB by default).";
    }
    if (error.status === 415) {
      return "The file type or MIME type is not supported. Choose a PDF invoice or CSV bank statement.";
    }
    if (error.status === 422) {
      return error.message || "The file content is invalid or malformed.";
    }
    if (error.status >= 500) {
      return "The document service is temporarily unavailable. Try again shortly.";
    }
    return error.message;
  }
  return error instanceof Error
    ? error.message
    : "The document could not be uploaded.";
}

function formatProcessingStatus(status: DocumentProcessingStatus) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function UploadNotice({
  kind,
  children,
  documentId,
  onDismiss,
}: {
  kind: "success" | "error" | "info";
  children: React.ReactNode;
  documentId?: string;
  onDismiss: () => void;
}) {
  const colors = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-900",
    error: "border-rose-200 bg-rose-50 text-rose-900",
    info: "border-sky-200 bg-sky-50 text-sky-950",
  };
  const Icon =
    kind === "success" ? CheckCircle2 : kind === "error" ? AlertCircle : FileText;

  return (
    <div
      aria-live={kind === "error" ? "assertive" : "polite"}
      className={`flex items-start gap-3 rounded-lg border px-4 py-3 text-sm ${colors[kind]}`}
      role={kind === "error" ? "alert" : "status"}
    >
      <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <p>{children}</p>
        {documentId ? (
          <p className="mt-1 break-all text-xs">
            Existing document ID: <code>{documentId}</code>
          </p>
        ) : null}
      </div>
      <button
        aria-label="Dismiss message"
        className="rounded p-0.5 opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current"
        onClick={onDismiss}
        type="button"
      >
        <X aria-hidden="true" className="size-4" />
      </button>
    </div>
  );
}

function extractionStatusLabel(status: string) {
  const labels: Record<string, string> = {
    completed: "Text extracted",
    partial: "Partially extracted",
    needs_ocr: "OCR required",
    awaiting_ai: "Awaiting AI",
    failed: "Extraction failed",
  };

  return labels[status] ?? status;
}

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<DocumentMetadata[]>([]);
  const [total, setTotal] = useState(0);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<{
    kind: "success" | "error" | "info";
    message: string;
    documentId?: string;
  } | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const uploadInFlightRef = useRef(false);
  const normalizeInFlightRef = useRef(false);
  const initialLoadStartedRef = useRef(false);
  const [extractingDocumentId, setExtractingDocumentId] =
    useState<string | null>(null);

  const [extractionResults, setExtractionResults] = useState<
    Record<string, DocumentExtractionMetadata>
  >({});

  const [hydratingDocumentIds, setHydratingDocumentIds] = useState<
    Record<string, boolean>
  >({});

  const [extractionErrors, setExtractionErrors] = useState<
    Record<string, string>
  >({});

  const [normalizingDocumentId, setNormalizingDocumentId] = useState<
    string | null
  >(null);

  const [normalizationResults, setNormalizationResults] = useState<
    Record<string, DocumentNormalizationResult>
  >({});

  const [persistedNormalizedByDoc, setPersistedNormalizedByDoc] = useState<
    Record<string, boolean>
  >({});

  const [normalizationErrors, setNormalizationErrors] = useState<
    Record<string, string>
  >({});

  const hydrateDocumentStates = useCallback(
    async (items: DocumentMetadata[]) => {
      if (!items.length) return;
      setHydratingDocumentIds((current) => {
        const next = { ...current };
        for (const item of items) next[item.id] = true;
        return next;
      });
      const results = await Promise.allSettled(
        items.map(async (item) => {
          const extractions = await getDocumentExtractions(item.id);
          const latest = extractions[0];
          let isNormalized = false;
          if (
            item.processing_status === "completed" &&
            latest &&
            (latest.extraction_status === "completed" ||
              latest.extraction_status === "partial")
          ) {
            if (item.document_type === "invoice_pdf") {
              const invoicePage = await getInvoicesByDocument(item.id).catch(
                () => null,
              );
              isNormalized = Boolean(
                invoicePage?.items.some((inv) => inv.extraction_id === latest.id),
              );
            } else {
              const txPage = await getTransactionsByDocument(item.id, {
                limit: 20,
                offset: 0,
              }).catch(() => null);
              isNormalized = Boolean(
                txPage?.items.some((tx) => tx.extraction_id === latest.id),
              );
            }
          }
          return {
            documentId: item.id,
            latest,
            isNormalized,
          };
        }),
      );
      const extractionUpdates: Record<string, DocumentExtractionMetadata> = {};
      const normalizedUpdates: Record<string, boolean> = {};
      for (const entry of results) {
        if (entry.status === "fulfilled") {
          if (entry.value.latest) {
            extractionUpdates[entry.value.documentId] = entry.value.latest;
          }
          normalizedUpdates[entry.value.documentId] = entry.value.isNormalized;
        }
      }
      if (Object.keys(extractionUpdates).length > 0) {
        setExtractionResults((current) => ({ ...current, ...extractionUpdates }));
      }
      setPersistedNormalizedByDoc((current) => ({
        ...current,
        ...normalizedUpdates,
      }));
      setHydratingDocumentIds((current) => {
        const next = { ...current };
        for (const item of items) delete next[item.id];
        return next;
      });
    },
    [],
  );

  const loadDocuments = useCallback(async (reset = true) => {
    if (reset) {
      setIsLoading(true);
      setListError(null);
    } else {
      setIsLoadingMore(true);
    }

    try {
      const offset = reset ? 0 : documents.length;
      const page = await getDocuments({ limit: PAGE_SIZE, offset });
      setDocuments((current) =>
        reset ? page.items : [...current, ...page.items],
      );
      setTotal(page.total);
      setListError(null);
      void hydrateDocumentStates(page.items);
    } catch (error) {
      setListError(
        error instanceof Error
          ? error.message
          : "Documents could not be loaded from the API.",
      );
    } finally {
      setIsLoading(false);
      setIsLoadingMore(false);
    }
  }, [documents.length, hydrateDocumentStates]);

  async function handleExtract(documentId: string) {
    if (extractingDocumentId || normalizeInFlightRef.current) return;

    setExtractingDocumentId(documentId);

    setExtractionErrors((current) => {
      const next = { ...current };
      delete next[documentId];
      return next;
    });

    const existingExtraction = extractionResults[documentId];
    const existingDocument = documents.find((doc) => doc.id === documentId);
    const shouldForce = Boolean(
      existingExtraction ||
        existingDocument?.processing_status === "completed" ||
        existingDocument?.processing_status === "failed",
    );

    try {
      const result = await extractDocument(documentId, shouldForce);

      setExtractionResults((current) => ({
        ...current,
        [documentId]: result,
      }));
      setNormalizationResults((current) => {
        const next = { ...current };
        delete next[documentId];
        return next;
      });
      setNormalizationErrors((current) => {
        const next = { ...current };
        delete next[documentId];
        return next;
      });
      const nextStatus: DocumentProcessingStatus =
        result.extraction_status === "completed" ||
        result.extraction_status === "partial"
          ? "completed"
          : "failed";
      const refreshedDocument = await getDocument(documentId).catch(() => null);
      const updatedDocument =
        refreshedDocument ??
        (existingDocument
          ? { ...existingDocument, processing_status: nextStatus }
          : null);
      setDocuments((current) =>
        current.map((doc) =>
          doc.id === documentId
            ? (refreshedDocument ?? { ...doc, processing_status: nextStatus })
            : doc,
        ),
      );
      if (updatedDocument) {
        void hydrateDocumentStates([updatedDocument]);
      } else {
        setPersistedNormalizedByDoc((current) => ({
          ...current,
          [documentId]: false,
        }));
      }
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : "Text extraction failed. Please try again.";

      setExtractionErrors((current) => ({
        ...current,
        [documentId]: message,
      }));
    } finally {
      setExtractingDocumentId(null);
    }
  }

  async function handleNormalize(documentId: string) {
    if (
      normalizeInFlightRef.current ||
      normalizingDocumentId !== null ||
      extractingDocumentId !== null
    ) {
      return;
    }

    normalizeInFlightRef.current = true;
    setNormalizingDocumentId(documentId);
    setNormalizationErrors((current) => {
      const next = { ...current };
      delete next[documentId];
      return next;
    });

    try {
      const result = await normalizeDocument(documentId);
      setNormalizationResults((current) => ({
        ...current,
        [documentId]: result,
      }));
      const refreshedDocument = await getDocument(documentId).catch(() => null);
      if (refreshedDocument) {
        setDocuments((current) =>
          current.map((doc) =>
            doc.id === documentId ? refreshedDocument : doc,
          ),
        );
        void hydrateDocumentStates([refreshedDocument]);
      } else if (result.created_count > 0 || result.existing_count > 0) {
        setPersistedNormalizedByDoc((current) => ({
          ...current,
          [documentId]: true,
        }));
      }
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : "Normalization failed. Please try again.";
      setNormalizationErrors((current) => ({
        ...current,
        [documentId]: message,
      }));
    } finally {
      normalizeInFlightRef.current = false;
      setNormalizingDocumentId(null);
    }
  }

  useEffect(() => {
    if (initialLoadStartedRef.current) return;
    initialLoadStartedRef.current = true;
    void loadDocuments(true);
  }, [loadDocuments]);

  function chooseFile(file: File | undefined) {
    if (!file) return;
    setUploadNotice(null);
    const validationError = validateSelectedFile(file);
    if (validationError) {
      setSelectedFile(null);
      setFileError(validationError);
      return;
    }
    setFileError(null);
    setSelectedFile(file);
  }

  async function submitUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || uploadInFlightRef.current) return;

    uploadInFlightRef.current = true;
    setIsUploading(true);
    setUploadNotice(null);
    try {
      const uploaded = await uploadDocument(selectedFile);
      setUploadNotice({
        kind: "success",
        message: `${uploaded.original_filename} uploaded. Current processing status: ${formatProcessingStatus(uploaded.processing_status)}.`,
      });
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await loadDocuments(true);
    } catch (error) {
      if (
        error instanceof ApiError &&
        error.status === 409 &&
        error.code === "duplicate_document"
      ) {
        setUploadNotice({
          kind: "info",
          message:
            "This file's contents have already been uploaded. The existing document was not duplicated.",
          documentId: error.documentId,
        });
        setSelectedFile(null);
        if (fileInputRef.current) fileInputRef.current.value = "";
        await loadDocuments(true);
      } else {
        setUploadNotice({
          kind: "error",
          message: describeUploadError(error),
        });
      }
    } finally {
      uploadInFlightRef.current = false;
      setIsUploading(false);
    }
  }

  const visibleListError = listError && !isLoading ? (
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
            Could not load documents
          </p>
          <p className="mt-1 text-sm text-rose-800">{listError}</p>
        </div>
      </div>
      <Button
        className="shrink-0"
        disabled={isLoading}
        onClick={() => void loadDocuments(true)}
        variant="outline"
      >
        <RefreshCw aria-hidden="true" />
        Retry
      </Button>
    </div>
  ) : null;

  return (
    <DashboardShell>
      <PageHeading
        description="Upload supplier invoices and bank statements, then track the records stored in your workspace."
        title="Documents"
      />

      <div className="space-y-5">
        {uploadNotice ? (
          <UploadNotice
            documentId={uploadNotice.documentId}
            kind={uploadNotice.kind}
            onDismiss={() => setUploadNotice(null)}
          >
            {uploadNotice.message}
          </UploadNotice>
        ) : null}

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="px-5 pt-5 pb-2 sm:px-6">
            <CardTitle className="text-[15px]">Upload documents</CardTitle>
            <CardDescription className="mt-1">
              PDF invoices and CSV bank statements · 10 MiB default upload limit
              (server-configurable)
            </CardDescription>
          </CardHeader>
          <CardContent className="p-5 pt-3 sm:p-6 sm:pt-4">
            <form onSubmit={submitUpload}>
              <div
                className={`rounded-xl border border-dashed px-5 py-8 text-center transition-colors sm:py-10 ${isDragging
                    ? "border-primary bg-emerald-50/60"
                    : "border-slate-300 bg-slate-50/50"
                  }`}
                onDragEnter={(event) => {
                  event.preventDefault();
                  setIsDragging(true);
                }}
                onDragLeave={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node)) {
                    setIsDragging(false);
                  }
                }}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  setIsDragging(false);
                  const files = Array.from(event.dataTransfer.files);
                  if (files.length > 1) {
                    setSelectedFile(null);
                    setFileError("Choose one document at a time.");
                    return;
                  }
                  chooseFile(files[0]);
                }}
              >
                <input
                  accept=".pdf,.csv,application/pdf,text/csv"
                  className="sr-only"
                  onChange={(event) => {
                    chooseFile(event.currentTarget.files?.[0]);
                    event.currentTarget.value = "";
                  }}
                  ref={fileInputRef}
                  type="file"
                />
                <span className="mx-auto flex size-11 items-center justify-center rounded-full bg-white text-primary shadow-xs ring-1 ring-border/70">
                  <Upload aria-hidden="true" className="size-5" />
                </span>
                <p className="mt-4 text-sm font-semibold text-foreground">
                  Drop a PDF or CSV file here
                </p>
                <p className="mt-1 text-sm text-muted-foreground">
                  or choose a file from your device
                </p>
                <Button
                  className="mt-4"
                  disabled={isUploading}
                  onClick={() => fileInputRef.current?.click()}
                  type="button"
                  variant="outline"
                >
                  Browse files
                </Button>
                <p className="mt-3 text-xs text-muted-foreground">
                  File contents are validated by the document service before
                  storage.
                </p>
              </div>

              {fileError ? (
                <p aria-live="assertive" className="mt-3 text-sm text-rose-700" role="alert">
                  {fileError}
                </p>
              ) : null}

              {selectedFile ? (
                <div className="mt-4 flex flex-col gap-3 rounded-lg border border-border bg-white p-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-primary">
                      <FileText aria-hidden="true" className="size-[18px]" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">
                        {selectedFile.name}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {formatFileSize(selectedFile.size)} ·{" "}
                        {selectedFile.name.toLowerCase().endsWith(".pdf")
                          ? "Invoice PDF"
                          : "Bank statement CSV"}
                      </p>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      aria-label={`Remove ${selectedFile.name}`}
                      className="rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                      disabled={isUploading}
                      onClick={() => {
                        setSelectedFile(null);
                        setFileError(null);
                      }}
                      type="button"
                    >
                      <X aria-hidden="true" className="size-4" />
                    </button>
                    <Button disabled={isUploading} type="submit">
                      {isUploading ? (
                        <LoaderCircle
                          aria-hidden="true"
                          className="animate-spin"
                        />
                      ) : (
                        <Upload aria-hidden="true" />
                      )}
                      {isUploading ? "Uploading…" : "Upload"}
                    </Button>
                  </div>
                </div>
              ) : null}
            </form>
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-col gap-3 border-b border-border/70 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
            <div>
              <CardTitle className="text-[15px]">Your documents</CardTitle>
              <CardDescription className="mt-1">
                {isLoading
                  ? "Loading stored documents…"
                  : `${total.toLocaleString()} ${total === 1 ? "document" : "documents"} in your workspace`}
              </CardDescription>
            </div>
            <Button
              disabled={isLoading}
              onClick={() => void loadDocuments(true)}
              size="sm"
              variant="outline"
            >
              <RefreshCw
                aria-hidden="true"
                className={isLoading ? "animate-spin" : ""}
              />
              Refresh
            </Button>
          </CardHeader>
          <CardContent className="p-0">
            {visibleListError && documents.length === 0 ? (
              <div className="p-5 sm:p-6">{visibleListError}</div>
            ) : isLoading ? (
              <div
                aria-label="Loading documents"
                aria-live="polite"
                className="space-y-3 p-5"
                role="status"
              >
                <span className="sr-only">Loading documents</span>
                {[0, 1, 2].map((row) => (
                  <div
                    className="h-14 animate-pulse rounded-lg bg-muted"
                    key={row}
                  />
                ))}
              </div>
            ) : documents.length === 0 ? (
              <div className="p-5 sm:p-6">
                <EmptyState
                  description="Uploaded invoices and bank statements will appear here with their current processing status."
                  icon={FileUp}
                  title="No documents yet"
                />
              </div>
            ) : (
              <>
                {visibleListError ? (
                  <div className="p-5 pb-0 sm:px-6">{visibleListError}</div>
                ) : null}
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-left text-sm">
                    <thead>
                      <tr className="bg-slate-50/70 text-xs text-muted-foreground">
                        <th className="px-5 py-3 font-medium sm:px-6">
                          Document
                        </th>
                        <th className="px-4 py-3 font-medium">Type</th>
                        <th className="px-4 py-3 font-medium">Uploaded</th>
                        <th className="px-4 py-3 font-medium">Status</th>
                        <th className="px-4 py-3 font-medium">Extraction</th>
                        <th className="px-4 py-3 font-medium">Actions</th>
                        <th className="px-5 py-3 text-right font-medium sm:px-6">
                          Identifier
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {documents.map((document) => {
                        const latestExtraction = extractionResults[document.id];
                        return (
                        <tr
                          className="border-t border-border/60"
                          key={document.id}
                        >
                          <th
                            className="max-w-[260px] px-5 py-4 font-medium sm:px-6"
                            scope="row"
                          >
                            <Link
                              className="block truncate text-foreground hover:text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                              href={`/documents/${encodeURIComponent(document.id)}`}
                              title={document.original_filename}
                            >
                              {document.original_filename}
                            </Link>
                            <span className="mt-1 block text-xs font-normal text-muted-foreground">
                              {formatFileSize(document.file_size)}
                            </span>
                          </th>
                          <td className="px-4 py-4 text-muted-foreground">
                            {documentTypeLabel(document.document_type)}
                          </td>
                          <td className="px-4 py-4 text-muted-foreground">
                            {formatDate(document.created_at)}
                          </td>
                          <td className="px-4 py-4">
                            <StatusBadge
                              status={formatProcessingStatus(
                                document.processing_status,
                              )}
                            />
                          </td>
                          <td className="px-4 py-4">
                            {extractionResults[document.id] ? (
                              <div className="space-y-1">
                                <StatusBadge
                                  status={extractionStatusLabel(
                                    extractionResults[document.id].extraction_status,
                                  )}
                                />
                                <p className="text-xs text-muted-foreground">
                                  Version {extractionResults[document.id].extraction_version}
                                </p>
                              </div>
                            ) : (
                              <span className="text-xs text-muted-foreground">
                                Not extracted in this session
                              </span>
                            )}

                            {extractionErrors[document.id] ? (
                              <p
                                className="mt-2 max-w-[220px] text-xs text-rose-700"
                                role="alert"
                              >
                                {extractionErrors[document.id]}
                              </p>
                            ) : null}
                          </td>

                          <td className="px-4 py-4">
                            <div className="flex flex-col items-start gap-2">
                              <Button
                                disabled={
                                  extractingDocumentId !== null ||
                                  normalizingDocumentId !== null
                                }
                                onClick={() => void handleExtract(document.id)}
                                size="sm"
                                variant="outline"
                              >
                                {extractingDocumentId === document.id ? (
                                  <LoaderCircle
                                    aria-hidden="true"
                                    className="animate-spin"
                                  />
                                ) : (
                                  <FileText aria-hidden="true" />
                                )}

                                {extractingDocumentId === document.id
                                  ? "Extracting…"
                                  : extractionResults[document.id]
                                        ?.extraction_status === "awaiting_ai" ||
                                      extractionResults[document.id]
                                        ?.extraction_status === "failed" ||
                                      document.processing_status === "failed"
                                    ? "Retry extraction"
                                    : extractionResults[document.id]
                                      ? "Re-extract"
                                      : "Extract text"}
                              </Button>

                              <DocumentNormalizeAction
                                document={document}
                                isBusy={
                                  extractingDocumentId !== null ||
                                  normalizingDocumentId !== null
                                }
                                isCheckingExtraction={Boolean(
                                  hydratingDocumentIds[document.id],
                                )}
                                isNormalizing={
                                  normalizingDocumentId === document.id
                                }
                                isPersistedNormalized={Boolean(
                                  persistedNormalizedByDoc[document.id],
                                )}
                                latestExtraction={latestExtraction}
                                normalizationError={
                                  normalizationErrors[document.id]
                                }
                                normalizationResult={
                                  normalizationResults[document.id]
                                }
                                onNormalize={(id) => void handleNormalize(id)}
                              />

                              {extractionResults[document.id]?.extraction_status ===
                                "completed" ||
                              extractionResults[document.id]?.extraction_status ===
                                "partial" ? (
                                <Link
                                  className={buttonVariants({
                                    size: "sm",
                                    variant: "ghost",
                                  })}
                                  href={`/documents/${encodeURIComponent(document.id)}`}
                                >
                                  View extracted text
                                </Link>
                              ) : null}

                              {extractionResults[document.id]?.extraction_status ===
                                "awaiting_ai" ? (
                                <span className="max-w-[200px] text-xs text-amber-700">
                                  Raw extraction is available; AI structuring is pending
                                  {typeof extractionResults[document.id]
                                    .validation_errors?.[0]?.code === "string"
                                    ? ` (${String(extractionResults[document.id].validation_errors[0].code)})`
                                    : ""}
                                  .
                                </span>
                              ) : null}
                            </div>
                          </td>
                          <td
                            className="px-5 py-4 text-right font-mono text-xs text-muted-foreground sm:px-6"
                            title={document.id}
                          >
                            {document.id.slice(0, 8)}
                          </td>
                        </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {documents.length < total ? (
                  <div className="flex justify-center border-t border-border/60 p-4">
                    <Button
                      disabled={isLoadingMore}
                      onClick={() => void loadDocuments(false)}
                      variant="outline"
                    >
                      {isLoadingMore ? (
                        <LoaderCircle
                          aria-hidden="true"
                          className="animate-spin"
                        />
                      ) : null}
                      {isLoadingMore ? "Loading…" : "Load more"}
                    </Button>
                  </div>
                ) : null}
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </DashboardShell>
  );
}
