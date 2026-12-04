"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  FileSearch,
  FileText,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { EmptyState } from "@/components/dashboard/empty-state";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import {
  CANONICAL_TRANSACTIONS_PAGE_SIZE,
  CanonicalTransactionsCard,
} from "@/components/documents/canonical-transactions-card";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  ApiError,
  extractDocument,
  getDocument,
  getDocumentExtractions,
  getInvoicesByDocument,
  getTransactionsByDocument,
  normalizeDocument,
  type BankTransaction,
  type DocumentExtractionMetadata,
  type DocumentMetadata,
  type DocumentNormalizationResult,
  type ExtractedCsvRow,
  type ExtractedPdfPage,
  type Invoice,
  type ValidatedInvoiceExtraction,
} from "@/lib/api-client";
import { formatCurrencyAmount } from "@/lib/formatters";

const TRANSACTION_FETCH_BATCH_SIZE = 100;
export const CSV_ROWS_PAGE_SIZE = 50;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asStringOrNull(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function formatDate(value: string | null) {
  if (!value) return "Not provided";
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

function formatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatProcessingStatus(status: string) {
  return status.charAt(0).toUpperCase() + status.slice(1);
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

function formatFieldLabel(fieldName: string) {
  return fieldName
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function formatMoney(value: string | null, currency: string | null) {
  if (value === null) return "Not provided";
  if (currency && /^[A-Z]{3}$/.test(currency)) {
    return formatCurrencyAmount(value, currency);
  }
  return value;
}

function extractPdfPages(raw: Record<string, unknown>): ExtractedPdfPage[] {
  const pages = raw.text_pages;
  if (!Array.isArray(pages)) return [];
  return pages.flatMap((item) => {
    if (!isRecord(item)) return [];
    const pageNumber = item.page_number;
    const text = item.text;
    if (typeof pageNumber !== "number" || typeof text !== "string") return [];
    return [{ page_number: pageNumber, text }];
  });
}

function extractValidatedInvoice(
  raw: Record<string, unknown>,
): ValidatedInvoiceExtraction | null {
  const value = raw.validated_extraction;
  if (!isRecord(value)) return null;

  const lineItems = Array.isArray(value.line_items)
    ? value.line_items.flatMap((item) =>
        isRecord(item)
          ? [
              {
                description: asStringOrNull(item.description),
                quantity: asStringOrNull(item.quantity),
                unit_price: asStringOrNull(item.unit_price),
                tax_amount: asStringOrNull(item.tax_amount),
                line_total: asStringOrNull(item.line_total),
              },
            ]
          : [],
      )
    : [];

  const fieldEvidence = Array.isArray(value.field_evidence)
    ? value.field_evidence.flatMap((item) => {
        if (!isRecord(item)) return [];
        const fieldName = item.field_name;
        const pageNumber = item.page_number;
        const snippet = item.snippet;
        if (
          typeof fieldName !== "string" ||
          typeof pageNumber !== "number" ||
          typeof snippet !== "string"
        ) {
          return [];
        }
        return [
          {
            field_name: fieldName,
            page_number: pageNumber,
            snippet,
          },
        ];
      })
    : [];

  return {
    invoice_number: asStringOrNull(value.invoice_number),
    vendor_name: asStringOrNull(value.vendor_name),
    invoice_date: asStringOrNull(value.invoice_date),
    due_date: asStringOrNull(value.due_date),
    currency: asStringOrNull(value.currency),
    subtotal: asStringOrNull(value.subtotal),
    tax_amount: asStringOrNull(value.tax_amount),
    total_amount: asStringOrNull(value.total_amount),
    purchase_order_number: asStringOrNull(value.purchase_order_number),
    line_items: lineItems,
    field_evidence: fieldEvidence,
  };
}

function extractCsvMapping(raw: Record<string, unknown>): Record<string, string> {
  const mapping = raw.column_mapping;
  if (!isRecord(mapping)) return {};
  const result: Record<string, string> = {};
  for (const [key, val] of Object.entries(mapping)) {
    if (typeof val === "string") result[key] = val;
  }
  return result;
}

function extractCsvRows(raw: Record<string, unknown>): ExtractedCsvRow[] {
  const rows = raw.rows;
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((item) => {
    if (!isRecord(item) || typeof item.source_row_number !== "number") {
      return [];
    }
    const direction =
      item.direction === "debit" || item.direction === "credit"
        ? item.direction
        : null;
    const status = item.status === "invalid" ? "invalid" : "parsed";
    const errors = Array.isArray(item.errors)
      ? item.errors.filter((err): err is string => typeof err === "string")
      : [];
    return [
      {
        source_row_number: item.source_row_number,
        transaction_date: asStringOrNull(item.transaction_date),
        description: asStringOrNull(item.description),
        reference_number: asStringOrNull(item.reference_number),
        direction,
        amount: asStringOrNull(item.amount),
        currency: asStringOrNull(item.currency),
        status,
        errors,
      },
    ];
  });
}

function CopyTextButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }

  return (
    <Button
      disabled={!text}
      onClick={() => void copy()}
      size="sm"
      type="button"
      variant="outline"
    >
      {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      {copied ? "Copied" : "Copy text"}
    </Button>
  );
}

function PdfPagesCard({
  pages,
  title,
  description,
}: {
  pages: ExtractedPdfPage[];
  title: string;
  description: string;
}) {
  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
        <CardTitle className="text-[15px]">{title}</CardTitle>
        <CardDescription className="mt-1">{description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 p-5 sm:p-6">
        {pages.length ? (
          pages.map((page) => (
            <section
              className="rounded-lg border border-border/70 bg-slate-50/70 p-4"
              key={page.page_number}
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Page {page.page_number}
                </h3>
                <CopyTextButton text={page.text} />
              </div>
              {page.text.trim() ? (
                <pre className="max-h-[420px] overflow-auto rounded-md border border-border/60 bg-white p-4 font-mono text-xs leading-relaxed whitespace-pre-wrap text-foreground">
                  {page.text}
                </pre>
              ) : (
                <p className="text-xs text-muted-foreground">
                  No extractable text was found on this page.
                </p>
              )}
            </section>
          ))
        ) : (
          <EmptyState
            description="No PDF text pages were stored in this extraction result."
            icon={FileSearch}
            title="No page text available"
          />
        )}
      </CardContent>
    </Card>
  );
}

function ValidatedInvoiceCard({
  invoice,
}: {
  invoice: ValidatedInvoiceExtraction;
}) {
  const fields = [
    ["Supplier", invoice.vendor_name ?? "Not provided"],
    ["Invoice number", invoice.invoice_number ?? "Not provided"],
    ["Invoice date", formatDate(invoice.invoice_date)],
    ["Due date", formatDate(invoice.due_date)],
    ["Currency", invoice.currency ?? "Not provided"],
    ["PO number", invoice.purchase_order_number ?? "Not provided"],
    ["Subtotal", formatMoney(invoice.subtotal, invoice.currency)],
    ["Tax amount", formatMoney(invoice.tax_amount, invoice.currency)],
    ["Total amount", formatMoney(invoice.total_amount, invoice.currency)],
  ] as const;

  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
        <CardTitle className="text-[15px]">
          Structured invoice fields
        </CardTitle>
        <CardDescription className="mt-1">
          Schema-validated fields and verifiable page snippets returned by
          extraction.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5 p-5 sm:p-6">
        <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          {fields.map(([label, value]) => (
            <div
              className="rounded-lg border border-border/60 bg-slate-50/70 p-3"
              key={label}
            >
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="mt-1 font-medium break-words tabular-nums">
                {value}
              </dd>
            </div>
          ))}
        </dl>

        {invoice.line_items.length ? (
          <section>
            <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              Line items ({invoice.line_items.length})
            </h3>
            <div className="overflow-x-auto rounded-lg border border-border/70">
              <table className="w-full min-w-[540px] text-left text-xs">
                <thead>
                  <tr className="bg-slate-50 text-muted-foreground">
                    <th className="px-3 py-2 font-medium">Description</th>
                    <th className="px-3 py-2 text-right font-medium">Qty</th>
                    <th className="px-3 py-2 text-right font-medium">
                      Unit price
                    </th>
                    <th className="px-3 py-2 text-right font-medium">Tax</th>
                    <th className="px-3 py-2 text-right font-medium">
                      Line total
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {invoice.line_items.map((item, index) => (
                    <tr
                      className="border-t border-border/60"
                      key={`${index}-${item.description ?? "item"}`}
                    >
                      <td className="px-3 py-2">
                        {item.description ?? "Not provided"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.quantity ?? "—"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.unit_price
                          ? formatMoney(item.unit_price, invoice.currency)
                          : "—"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {item.tax_amount
                          ? formatMoney(item.tax_amount, invoice.currency)
                          : "—"}
                      </td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">
                        {item.line_total
                          ? formatMoney(item.line_total, invoice.currency)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}

        {invoice.field_evidence.length ? (
          <section>
            <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              Verified source citations
            </h3>
            <ul className="space-y-2">
              {invoice.field_evidence.map((evidence, index) => (
                <li
                  className="rounded-lg border border-border/60 bg-white p-3 text-xs"
                  key={`${evidence.field_name}-${evidence.page_number}-${index}`}
                >
                  <span className="font-semibold">
                    {formatFieldLabel(evidence.field_name)}
                  </span>
                  {" · "}
                  <span className="text-muted-foreground">
                    Page {evidence.page_number}
                  </span>
                  <blockquote className="mt-1.5 border-l-2 border-emerald-300 pl-2.5 font-mono text-[11px] text-slate-700">
                    {evidence.snippet}
                  </blockquote>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function CsvExtractionCard({
  columnMapping,
  rows,
  initialPage = 0,
}: {
  columnMapping: Record<string, string>;
  rows: ExtractedCsvRow[];
  initialPage?: number;
}) {
  const [page, setPage] = useState(initialPage);
  const mappingEntries = Object.entries(columnMapping);
  const totalPages = Math.max(1, Math.ceil(rows.length / CSV_ROWS_PAGE_SIZE));
  const currentPage = Math.min(Math.max(page, 0), totalPages - 1);
  const startIndex = currentPage * CSV_ROWS_PAGE_SIZE;
  const visibleRows = useMemo(
    () => rows.slice(startIndex, startIndex + CSV_ROWS_PAGE_SIZE),
    [rows, startIndex],
  );
  const rangeStart = visibleRows.length === 0 ? 0 : startIndex + 1;
  const rangeEnd = startIndex + visibleRows.length;

  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
        <CardTitle className="text-[15px]">
          Extracted bank statement rows ({rows.length.toLocaleString()})
        </CardTitle>
        <CardDescription className="mt-1">
          Deterministic CSV parsing output preserved by source row number.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4 p-5 sm:p-6">
        {mappingEntries.length ? (
          <div className="flex flex-wrap gap-2">
            {mappingEntries.map(([field, header]) => (
              <span
                className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-700"
                key={field}
              >
                {formatFieldLabel(field)} → <code>{header}</code>
              </span>
            ))}
          </div>
        ) : null}

        {rows.length ? (
          <div className="space-y-4">
            <div className="overflow-x-auto rounded-lg border border-border/70">
              <table className="w-full min-w-[720px] text-left text-xs">
                <thead>
                  <tr className="bg-slate-50 text-muted-foreground">
                    <th className="px-3 py-2 font-medium">Row</th>
                    <th className="px-3 py-2 font-medium">Date</th>
                    <th className="px-3 py-2 font-medium">Description</th>
                    <th className="px-3 py-2 font-medium">Reference</th>
                    <th className="px-3 py-2 font-medium">Direction</th>
                    <th className="px-3 py-2 text-right font-medium">Amount</th>
                    <th className="px-3 py-2 font-medium">Row status</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((row) => (
                    <tr
                      className="border-t border-border/60"
                      key={row.source_row_number}
                    >
                      <td className="px-3 py-2 font-mono">
                        {row.source_row_number}
                      </td>
                      <td className="px-3 py-2">
                        {row.transaction_date
                          ? formatDate(row.transaction_date)
                          : "—"}
                      </td>
                      <td className="max-w-[260px] px-3 py-2">
                        <span
                          className="block truncate"
                          title={row.description ?? ""}
                        >
                          {row.description ?? "—"}
                        </span>
                        {row.errors.length ? (
                          <span className="mt-0.5 block text-rose-700">
                            {row.errors.join("; ")}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-2 font-mono">
                        {row.reference_number ?? "—"}
                      </td>
                      <td className="px-3 py-2 capitalize">
                        {row.direction ?? "—"}
                      </td>
                      <td className="px-3 py-2 text-right font-medium tabular-nums">
                        {row.amount
                          ? formatMoney(row.amount, row.currency)
                          : "—"}
                      </td>
                      <td className="px-3 py-2">
                        <StatusBadge
                          status={
                            row.status === "parsed" ? "Completed" : "Failed"
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex flex-col gap-3 border-t border-border/60 pt-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-muted-foreground">
                Showing {rangeStart.toLocaleString()}–
                {rangeEnd.toLocaleString()} of {rows.length.toLocaleString()}{" "}
                extracted {rows.length === 1 ? "row" : "rows"} · Page{" "}
                {(currentPage + 1).toLocaleString()} of{" "}
                {totalPages.toLocaleString()}
              </p>
              {totalPages > 1 ? (
                <div className="flex gap-2">
                  <Button
                    disabled={currentPage === 0}
                    onClick={() =>
                      setPage((current) => Math.max(0, current - 1))
                    }
                    size="sm"
                    type="button"
                    variant="outline"
                  >
                    <ChevronLeft aria-hidden="true" />
                    Previous
                  </Button>
                  <Button
                    disabled={currentPage >= totalPages - 1}
                    onClick={() =>
                      setPage((current) => Math.min(totalPages - 1, current + 1))
                    }
                    size="sm"
                    type="button"
                    variant="outline"
                  >
                    Next
                    <ChevronRight aria-hidden="true" />
                  </Button>
                </div>
              ) : null}
            </div>
          </div>
        ) : (
          <EmptyState
            description="No rows were extracted from this CSV document."
            icon={FileSearch}
            title="No CSV rows extracted"
          />
        )}
      </CardContent>
    </Card>
  );
}

export function DocumentExtractionDetail({
  documentId,
}: {
  documentId: string;
}) {
  const [document, setDocument] = useState<DocumentMetadata | null>(null);
  const [extractions, setExtractions] = useState<DocumentExtractionMetadata[]>(
    [],
  );
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadedDocumentId, setLoadedDocumentId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorDocumentId, setErrorDocumentId] = useState<string | null>(null);
  const [isExtracting, setIsExtracting] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [isNormalizing, setIsNormalizing] = useState(false);
  const [normalizationResult, setNormalizationResult] =
    useState<DocumentNormalizationResult | null>(null);
  const [normalizeError, setNormalizeError] = useState<string | null>(null);
  const [canonicalInvoices, setCanonicalInvoices] = useState<Invoice[]>([]);
  const [canonicalTransactions, setCanonicalTransactions] = useState<
    BankTransaction[]
  >([]);
  const [canonicalTransactionTotal, setCanonicalTransactionTotal] = useState(0);
  const [canonicalTransactionPage, setCanonicalTransactionPage] = useState(0);
  const [canonicalTransactionsLoading, setCanonicalTransactionsLoading] =
    useState(true);
  const [
    canonicalTransactionsLoadingMore,
    setCanonicalTransactionsLoadingMore,
  ] = useState(false);
  const [canonicalTransactionsError, setCanonicalTransactionsError] = useState<
    string | null
  >(null);
  const [reloadCount, setReloadCount] = useState(0);
  const txPageFetchInFlightRef = useRef(false);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [doc, history] = await Promise.all([
          getDocument(documentId),
          getDocumentExtractions(documentId),
        ]);
        if (!active) return;
        let invoices: Invoice[] = [];
        let transactions: BankTransaction[] = [];
        let transactionTotal = 0;
        let transactionError: string | null = null;
        if (doc.document_type === "invoice_pdf") {
          const invoicePage = await getInvoicesByDocument(documentId).catch(
            () => null,
          );
          if (invoicePage) invoices = invoicePage.items;
        } else {
          try {
            const txPage = await getTransactionsByDocument(documentId, {
              limit: TRANSACTION_FETCH_BATCH_SIZE,
              offset: 0,
            });
            transactions = txPage.items;
            transactionTotal = txPage.total;
          } catch (txLoadError) {
            transactionError =
              txLoadError instanceof Error
                ? txLoadError.message
                : "Canonical bank transactions could not be loaded.";
          }
        }
        if (!active) return;
        setDocument(doc);
        setExtractions(history);
        setCanonicalInvoices(invoices);
        setCanonicalTransactions(transactions);
        setCanonicalTransactionTotal(transactionTotal);
        setCanonicalTransactionPage(0);
        setCanonicalTransactionsError(transactionError);
        setCanonicalTransactionsLoading(false);
        setSelectedVersion((current) =>
          current !== null &&
          history.some((item) => item.extraction_version === current)
            ? current
            : (history[0]?.extraction_version ?? null),
        );
        setError(null);
        setErrorDocumentId(null);
        setLoadedDocumentId(documentId);
      } catch (loadError) {
        if (!active) return;
        setErrorDocumentId(documentId);
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Document extraction details could not be loaded.",
        );
        setCanonicalTransactionsLoading(false);
      } finally {
        if (active) setIsLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [documentId, reloadCount]);

  const currentError = errorDocumentId === documentId ? error : null;
  const loadingCurrentDocument =
    isLoading || (!currentError && loadedDocumentId !== documentId);

  const activeExtraction = useMemo(() => {
    if (!extractions.length) return null;
    if (selectedVersion === null) return extractions[0];
    return (
      extractions.find((item) => item.extraction_version === selectedVersion) ??
      extractions[0]
    );
  }, [extractions, selectedVersion]);

  async function runExtraction() {
    if (!document || isExtracting) return;
    setIsExtracting(true);
    setExtractError(null);
    const shouldForce = Boolean(
      extractions.length > 0 ||
        document.processing_status === "completed" ||
        document.processing_status === "failed",
    );
    try {
      const result = await extractDocument(document.id, shouldForce);
      setSelectedVersion(result.extraction_version);
      setNormalizationResult(null);
      setNormalizeError(null);
      if (document.document_type === "bank_statement_csv") {
        setCanonicalTransactionPage(0);
        setCanonicalTransactionsLoading(true);
      }
      setReloadCount((current) => current + 1);
    } catch (actionError) {
      setExtractError(
        actionError instanceof ApiError
          ? actionError.message
          : actionError instanceof Error
            ? actionError.message
            : "Text extraction failed. Please try again.",
      );
    } finally {
      setIsExtracting(false);
    }
  }

  async function retryCanonicalTransactions() {
    if (!document || canonicalTransactionsLoading) return;
    setCanonicalTransactionsLoading(true);
    setCanonicalTransactionsError(null);
    setCanonicalTransactionPage(0);
    try {
      const txPage = await getTransactionsByDocument(document.id, {
        limit: TRANSACTION_FETCH_BATCH_SIZE,
        offset: 0,
      });
      setCanonicalTransactions(txPage.items);
      setCanonicalTransactionTotal(txPage.total);
    } catch (txLoadError) {
      setCanonicalTransactions([]);
      setCanonicalTransactionTotal(0);
      setCanonicalTransactionsError(
        txLoadError instanceof Error
          ? txLoadError.message
          : "Canonical bank transactions could not be loaded.",
      );
    } finally {
      setCanonicalTransactionsLoading(false);
    }
  }

  async function handleCanonicalTransactionPageChange(nextPage: number) {
    if (!document || nextPage < 0) return;
    const effectiveTotal = Math.max(
      canonicalTransactionTotal,
      canonicalTransactions.length,
    );
    const totalPages = Math.max(
      1,
      Math.ceil(effectiveTotal / CANONICAL_TRANSACTIONS_PAGE_SIZE),
    );
    const clampedPage = Math.min(nextPage, totalPages - 1);
    const requiredCount = Math.min(
      effectiveTotal,
      (clampedPage + 1) * CANONICAL_TRANSACTIONS_PAGE_SIZE,
    );

    if (canonicalTransactions.length >= requiredCount) {
      setCanonicalTransactionPage(clampedPage);
      return;
    }

    if (txPageFetchInFlightRef.current || canonicalTransactionsLoadingMore) {
      return;
    }

    txPageFetchInFlightRef.current = true;
    setCanonicalTransactionsLoadingMore(true);
    setCanonicalTransactionsError(null);
    try {
      let loaded = canonicalTransactions;
      let latestTotal = effectiveTotal;

      while (loaded.length < Math.min(latestTotal, requiredCount)) {
        const txPage = await getTransactionsByDocument(document.id, {
          limit: TRANSACTION_FETCH_BATCH_SIZE,
          offset: loaded.length,
        });
        latestTotal = txPage.total;
        if (!txPage.items.length) {
          break;
        }
        loaded = [...loaded, ...txPage.items];
      }

      setCanonicalTransactions(loaded);
      setCanonicalTransactionTotal(latestTotal);
      const updatedTotalPages = Math.max(
        1,
        Math.ceil(
          Math.max(latestTotal, loaded.length) /
            CANONICAL_TRANSACTIONS_PAGE_SIZE,
        ),
      );
      setCanonicalTransactionPage(Math.min(clampedPage, updatedTotalPages - 1));
    } catch (txLoadError) {
      setCanonicalTransactionsError(
        txLoadError instanceof Error
          ? txLoadError.message
          : "Additional canonical bank transactions could not be loaded.",
      );
    } finally {
      txPageFetchInFlightRef.current = false;
      setCanonicalTransactionsLoadingMore(false);
    }
  }

  async function runNormalization() {
    if (!document || isNormalizing || isExtracting) return;
    setIsNormalizing(true);
    setNormalizeError(null);
    try {
      const result = await normalizeDocument(document.id);
      setNormalizationResult(result);
      if (document.document_type === "bank_statement_csv") {
        setCanonicalTransactionPage(0);
        setCanonicalTransactionsLoading(true);
      }
      setReloadCount((current) => current + 1);
    } catch (actionError) {
      setNormalizeError(
        actionError instanceof ApiError
          ? actionError.message
          : actionError instanceof Error
            ? actionError.message
            : "Normalization failed. Please try again.",
      );
    } finally {
      setIsNormalizing(false);
    }
  }

  const isSucceeded =
    activeExtraction?.extraction_status === "completed" ||
    activeExtraction?.extraction_status === "partial";
  const pdfPages = useMemo(
    () =>
      activeExtraction ? extractPdfPages(activeExtraction.raw_extraction) : [],
    [activeExtraction],
  );
  const validatedInvoice = useMemo(
    () =>
      activeExtraction
        ? extractValidatedInvoice(activeExtraction.raw_extraction)
        : null,
    [activeExtraction],
  );
  const csvMapping = useMemo(
    () =>
      activeExtraction ? extractCsvMapping(activeExtraction.raw_extraction) : {},
    [activeExtraction],
  );
  const csvRows = useMemo(
    () =>
      activeExtraction ? extractCsvRows(activeExtraction.raw_extraction) : [],
    [activeExtraction],
  );

  const actionButtonLabel = isExtracting
    ? "Extracting…"
    : activeExtraction?.extraction_status === "awaiting_ai" ||
        activeExtraction?.extraction_status === "failed" ||
        document?.processing_status === "failed"
      ? "Retry extraction"
      : activeExtraction
        ? "Re-extract"
        : "Extract text";

  return (
    <DashboardShell>
      <PageHeading
        actions={
          <div className="flex flex-wrap gap-2">
            {document ? (
              <Button
                disabled={
                  isExtracting || isNormalizing || loadingCurrentDocument
                }
                onClick={() => void runExtraction()}
                variant={
                  document.processing_status === "completed" && isSucceeded
                    ? "outline"
                    : "default"
                }
              >
                {isExtracting ? (
                  <LoaderCircle aria-hidden="true" className="animate-spin" />
                ) : (
                  <FileText aria-hidden="true" />
                )}
                {actionButtonLabel}
              </Button>
            ) : null}
            {document &&
            document.processing_status === "completed" &&
            isSucceeded ? (
              <Button
                disabled={
                  isNormalizing || isExtracting || loadingCurrentDocument
                }
                onClick={() => void runNormalization()}
              >
                {isNormalizing ? (
                  <LoaderCircle aria-hidden="true" className="animate-spin" />
                ) : (
                  <CheckCircle2 aria-hidden="true" />
                )}
                {isNormalizing ? "Normalizing…" : "Normalize"}
              </Button>
            ) : null}
            <Link
              className={buttonVariants({ variant: "outline" })}
              href="/documents"
            >
              <ArrowLeft aria-hidden="true" />
              All documents
            </Link>
          </div>
        }
        description="Inspect extracted text, structured fields, and validation results stored for this document."
        title={document ? document.original_filename : "Document extraction"}
      />

      {loadingCurrentDocument ? (
        <div
          aria-label="Loading document extraction"
          aria-live="polite"
          className="h-64 animate-pulse rounded-xl bg-muted"
          role="status"
        >
          <span className="sr-only">Loading document extraction</span>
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
              setErrorDocumentId(null);
              setIsLoading(true);
              setReloadCount((current) => current + 1);
            }}
            variant="outline"
          >
            <RefreshCw aria-hidden="true" />
            Retry
          </Button>
        </div>
      ) : document ? (
        <div className="space-y-5">
          {extractError ? (
            <div
              aria-live="assertive"
              className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
              role="alert"
            >
              <AlertCircle
                aria-hidden="true"
                className="mt-0.5 size-4 shrink-0"
              />
              {extractError}
            </div>
          ) : null}

          {normalizeError ? (
            <div
              aria-live="assertive"
              className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
              role="alert"
            >
              <AlertCircle
                aria-hidden="true"
                className="mt-0.5 size-4 shrink-0"
              />
              {normalizeError}
            </div>
          ) : null}

          {normalizationResult || canonicalInvoices.length > 0 ? (
            <Card className="rounded-xl border-border/80 py-0 shadow-xs">
              <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-[15px]">
                      Canonical normalization
                    </CardTitle>
                    <CardDescription className="mt-1">
                      Canonical financial records persisted from validated
                      extractions.
                    </CardDescription>
                  </div>
                  {normalizationResult ? (
                    <StatusBadge
                      status={
                        normalizationResult.created_count > 0
                          ? "Normalized"
                          : normalizationResult.existing_count > 0
                            ? "Already normalized"
                            : "Skipped"
                      }
                    />
                  ) : (
                    <StatusBadge status="Normalized" />
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-3 p-5 text-sm sm:p-6">
                {normalizationResult ? (
                  <div className="space-y-2 text-xs">
                    <p className="text-muted-foreground">
                      Extraction version {normalizationResult.extraction_version}{" "}
                      · {normalizationResult.created_count} created ·{" "}
                      {normalizationResult.existing_count} existing ·{" "}
                      {normalizationResult.skipped_count} skipped
                    </p>
                    {normalizationResult.results.some(
                      (row) => row.duplicate_invoice_ids.length > 0,
                    ) ? (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-950">
                        An invoice with the same vendor, invoice number, and
                        currency already exists in canonical storage. Both
                        records are preserved and flagged for review.
                      </p>
                    ) : null}
                    {normalizationResult.results.some(
                      (row) => row.errors.length > 0,
                    ) ? (
                      <ul className="space-y-1 text-rose-700">
                        {normalizationResult.results
                          .flatMap((row) => row.errors)
                          .map((err, index) => (
                            <li key={index}>{err}</li>
                          ))}
                      </ul>
                    ) : null}
                  </div>
                ) : null}

                {canonicalInvoices.length > 0 ? (
                  <ul className="space-y-2">
                    {canonicalInvoices.map((inv) => (
                      <li
                        className="rounded-lg border border-border/70 bg-slate-50/70 p-3 text-xs"
                        key={inv.id}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-foreground">
                            {inv.vendor.display_name} · {inv.invoice_number}
                          </span>
                          <span className="font-semibold tabular-nums">
                            {formatCurrencyAmount(inv.total_amount, inv.currency)}
                          </span>
                        </div>
                        <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
                          Canonical Invoice {inv.id} · Extraction {inv.extraction_id} ·{" "}
                          {inv.items.length}{" "}
                          {inv.items.length === 1 ? "line item" : "line items"}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {document.document_type === "bank_statement_csv" ? (
            <CanonicalTransactionsCard
              error={canonicalTransactionsError}
              isLoading={canonicalTransactionsLoading}
              isLoadingMore={canonicalTransactionsLoadingMore}
              onPageChange={(nextPage) =>
                void handleCanonicalTransactionPageChange(nextPage)
              }
              onRetry={() => void retryCanonicalTransactions()}
              page={canonicalTransactionPage}
              total={canonicalTransactionTotal}
              transactions={canonicalTransactions}
            />
          ) : null}

          <Card className="rounded-xl border-border/80 py-0 shadow-xs">
            <CardHeader className="px-5 pt-5 pb-3 sm:px-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge
                      status={formatProcessingStatus(document.processing_status)}
                    />
                    {activeExtraction ? (
                      <StatusBadge
                        status={extractionStatusLabel(
                          activeExtraction.extraction_status,
                        )}
                      />
                    ) : null}
                  </div>
                  <CardTitle className="mt-3 text-base">
                    Document metadata
                  </CardTitle>
                </div>
                {extractions.length > 1 ? (
                  <label className="text-xs font-medium text-muted-foreground">
                    Extraction version
                    <select
                      className="mt-1 block h-9 rounded-md border border-input bg-white px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      onChange={(event) =>
                        setSelectedVersion(Number(event.target.value))
                      }
                      value={activeExtraction?.extraction_version ?? ""}
                    >
                      {extractions.map((item) => (
                        <option
                          key={item.id}
                          value={item.extraction_version}
                        >
                          Version {item.extraction_version} (
                          {extractionStatusLabel(item.extraction_status)})
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
              </div>
            </CardHeader>
            <CardContent className="px-5 pb-5 sm:px-6">
              <dl className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <dt className="text-muted-foreground">Document type</dt>
                  <dd className="mt-1 font-medium">
                    {document.document_type === "invoice_pdf"
                      ? "Invoice PDF"
                      : "Bank statement CSV"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">File size</dt>
                  <dd className="mt-1 font-medium">
                    {formatFileSize(document.file_size)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Uploaded</dt>
                  <dd className="mt-1 font-medium">
                    {formatDate(document.created_at)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Document ID</dt>
                  <dd className="mt-1 break-all font-mono">{document.id}</dd>
                </div>
              </dl>
            </CardContent>
          </Card>

          {!activeExtraction ? (
            <EmptyState
              description="Click Extract text above to run extraction on this document and inspect the extracted text."
              icon={FileText}
              title="No extraction available yet"
            />
          ) : !isSucceeded ? (
            <>
              <div
                aria-live="polite"
                className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950"
                role="status"
              >
                <p className="font-semibold">
                  {activeExtraction.extraction_status === "awaiting_ai"
                    ? "Extraction did not complete AI structuring."
                    : activeExtraction.extraction_status === "needs_ocr"
                      ? "This PDF does not contain sufficient selectable text; OCR is required."
                      : "Extraction failed."}
                </p>
                <p className="mt-1 text-xs">
                  Version {activeExtraction.extraction_version} · Recorded{" "}
                  {formatDate(activeExtraction.extracted_at)}. Use Retry
                  extraction once the provider or document issue is resolved.
                </p>
              </div>

              {activeExtraction.validation_errors.length ? (
                <Card className="rounded-xl border-border/80 py-0 shadow-xs">
                  <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
                    <CardTitle className="text-[15px]">
                      Extraction errors
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 p-5 sm:p-6">
                    {activeExtraction.validation_errors.map((item, index) => (
                      <div
                        className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-xs text-rose-900"
                        key={index}
                      >
                        {typeof item.code === "string" ? (
                          <span className="font-mono font-semibold">
                            {item.code}:{" "}
                          </span>
                        ) : null}
                        <span>
                          {typeof item.message === "string"
                            ? item.message
                            : JSON.stringify(item)}
                        </span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              ) : null}

              {document.document_type === "invoice_pdf" && pdfPages.length ? (
                <details className="rounded-xl border border-border/80 bg-white p-5">
                  <summary className="cursor-pointer text-sm font-medium text-muted-foreground">
                    Inspect unvalidated raw PDF text ({pdfPages.length}{" "}
                    {pdfPages.length === 1 ? "page" : "pages"})
                  </summary>
                  <div className="mt-4">
                    <PdfPagesCard
                      description="Raw text extracted from the PDF before AI structuring completed."
                      pages={pdfPages}
                      title="Raw PDF text"
                    />
                  </div>
                </details>
              ) : null}
            </>
          ) : (
            <>
              <div
                aria-live="polite"
                className={`rounded-xl border p-4 text-sm ${
                  activeExtraction.extraction_status === "completed"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-950"
                    : "border-amber-200 bg-amber-50 text-amber-950"
                }`}
                role="status"
              >
                <p className="font-semibold">
                  {activeExtraction.extraction_status === "completed"
                    ? "Document successfully extracted."
                    : "Document partially extracted with validation warnings."}
                </p>
                <p className="mt-1 text-xs">
                  Version {activeExtraction.extraction_version} · Extracted{" "}
                  {formatDate(activeExtraction.extracted_at)}
                  {typeof activeExtraction.raw_extraction.model === "string"
                    ? ` · Model ${activeExtraction.raw_extraction.model}`
                    : ""}
                </p>
              </div>

              {document.document_type === "invoice_pdf" ? (
                <>
                  {validatedInvoice ? (
                    <ValidatedInvoiceCard invoice={validatedInvoice} />
                  ) : null}
                  <PdfPagesCard
                    description="Extracted text per PDF page preserved from the document."
                    pages={pdfPages}
                    title={`Extracted text (${pdfPages.length} ${pdfPages.length === 1 ? "page" : "pages"})`}
                  />
                </>
              ) : (
                <CsvExtractionCard
                  columnMapping={csvMapping}
                  key={activeExtraction.id}
                  rows={csvRows}
                />
              )}

              {activeExtraction.validation_errors.length ? (
                <Card className="rounded-xl border-border/80 py-0 shadow-xs">
                  <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
                    <CardTitle className="text-[15px]">
                      Validation notices ({activeExtraction.validation_errors.length})
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 p-5 sm:p-6">
                    {activeExtraction.validation_errors.map((item, index) => (
                      <div
                        className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950"
                        key={index}
                      >
                        {typeof item.field === "string" ? (
                          <span className="font-semibold">
                            {formatFieldLabel(item.field)}:{" "}
                          </span>
                        ) : null}
                        <span>
                          {typeof item.message === "string"
                            ? item.message
                            : JSON.stringify(item)}
                        </span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </DashboardShell>
  );
}
