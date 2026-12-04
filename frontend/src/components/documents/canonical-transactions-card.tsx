import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Landmark,
  LoaderCircle,
  RefreshCw,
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
import type { BankTransaction } from "@/lib/api-client";
import { formatCurrencyAmount } from "@/lib/formatters";

export const CANONICAL_TRANSACTIONS_PAGE_SIZE = 50;

function formatTransactionDate(value: string) {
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

function formatDirection(direction: BankTransaction["direction"]) {
  return direction === "debit" ? "Debit" : "Credit";
}

export interface CanonicalTransactionsCardProps {
  transactions: BankTransaction[];
  total: number;
  page?: number;
  isLoading: boolean;
  isLoadingMore?: boolean;
  error: string | null;
  onPageChange?: (nextPage: number) => void;
  onRetry?: () => void;
}

export function CanonicalTransactionsCard({
  transactions,
  total,
  page = 0,
  isLoading,
  isLoadingMore = false,
  error,
  onPageChange,
  onRetry,
}: CanonicalTransactionsCardProps) {
  const effectiveTotal = Math.max(total, transactions.length);
  const totalPages = Math.max(
    1,
    Math.ceil(effectiveTotal / CANONICAL_TRANSACTIONS_PAGE_SIZE),
  );
  const currentPage = Math.min(Math.max(page, 0), totalPages - 1);
  const startIndex = currentPage * CANONICAL_TRANSACTIONS_PAGE_SIZE;
  const endIndex = startIndex + CANONICAL_TRANSACTIONS_PAGE_SIZE;
  const visibleTransactions = transactions.slice(startIndex, endIndex);
  const showingRangeStart = visibleTransactions.length ? startIndex + 1 : 0;
  const showingRangeEnd = startIndex + visibleTransactions.length;
  const hasMultiplePages = totalPages > 1;
  const canGoPrevious = currentPage > 0 && !isLoadingMore;
  const canGoNext = currentPage + 1 < totalPages && !isLoadingMore;

  return (
    <Card className="rounded-xl border-border/80 py-0 shadow-xs">
      <CardHeader className="border-b border-border/70 px-5 py-4 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-[15px]">
              Canonical bank transactions
            </CardTitle>
            <CardDescription className="mt-1">
              {isLoading && transactions.length === 0
                ? "Loading canonical bank transactions…"
                : error && transactions.length === 0
                  ? "Canonical bank transactions could not be loaded."
                  : `${total.toLocaleString()} canonical bank ${total === 1 ? "transaction" : "transactions"} linked to this document.`}
            </CardDescription>
          </div>
          {!isLoading && !(error && transactions.length === 0) ? (
            <StatusBadge
              status={`${total.toLocaleString()} ${total === 1 ? "record" : "records"}`}
            />
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="p-5 sm:p-6">
        {isLoading && transactions.length === 0 ? (
          <div
            aria-label="Loading canonical bank transactions"
            aria-live="polite"
            className="space-y-3"
            role="status"
          >
            <span className="sr-only">Loading canonical bank transactions</span>
            {[0, 1, 2].map((row) => (
              <div
                className="h-10 animate-pulse rounded-lg bg-muted"
                key={row}
              />
            ))}
          </div>
        ) : error && transactions.length === 0 ? (
          <div className="space-y-3">
            <div
              aria-live="polite"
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
              <Button onClick={onRetry} size="sm" variant="outline">
                <RefreshCw aria-hidden="true" />
                Retry
              </Button>
            ) : null}
          </div>
        ) : transactions.length === 0 ? (
          <EmptyState
            description="No canonical bank transactions are stored for this document yet. Run Normalize after CSV extraction completes."
            icon={Landmark}
            title="No canonical transactions yet"
          />
        ) : (
          <div className="space-y-4">
            {error ? (
              <div
                aria-live="polite"
                className="flex items-center justify-between gap-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900"
                role="alert"
              >
                <span>{error}</span>
                {onRetry ? (
                  <Button onClick={onRetry} size="sm" variant="outline">
                    <RefreshCw aria-hidden="true" />
                    Retry
                  </Button>
                ) : null}
              </div>
            ) : null}

            {isLoadingMore ? (
              <div
                aria-live="polite"
                className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-950"
                role="status"
              >
                <LoaderCircle aria-hidden="true" className="size-3.5 animate-spin" />
                Loading canonical transactions for the next page…
              </div>
            ) : null}

            <div className="overflow-x-auto rounded-lg border border-border/70">
              <table className="w-full min-w-[760px] text-left text-xs">
                <thead>
                  <tr className="bg-slate-50 text-muted-foreground">
                    <th className="px-3 py-2 font-medium">Row</th>
                    <th className="px-3 py-2 font-medium">Date</th>
                    <th className="px-3 py-2 font-medium">Description</th>
                    <th className="px-3 py-2 font-medium">Reference</th>
                    <th className="px-3 py-2 font-medium">Direction</th>
                    <th className="px-3 py-2 text-right font-medium">Amount</th>
                    <th className="px-3 py-2 font-medium">Currency</th>
                    <th className="px-3 py-2 text-right font-medium">ID</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleTransactions.map((transaction) => (
                    <tr
                      className="border-t border-border/60"
                      key={transaction.id}
                    >
                      <td className="px-3 py-2 font-mono text-muted-foreground">
                        {transaction.source_row_number}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        {formatTransactionDate(transaction.transaction_date)}
                      </td>
                      <td className="max-w-[260px] px-3 py-2">
                        <span
                          className="block truncate"
                          title={transaction.description ?? ""}
                        >
                          {transaction.description || "No description"}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-mono">
                        {transaction.reference_number || "—"}
                      </td>
                      <td className="px-3 py-2">
                        <StatusBadge
                          status={formatDirection(transaction.direction)}
                        />
                      </td>
                      <td className="px-3 py-2 text-right font-medium whitespace-nowrap tabular-nums">
                        {formatCurrencyAmount(
                          transaction.amount,
                          transaction.currency,
                        )}
                      </td>
                      <td className="px-3 py-2 font-mono text-muted-foreground">
                        {transaction.currency}
                      </td>
                      <td
                        className="px-3 py-2 text-right font-mono text-muted-foreground"
                        title={transaction.id}
                      >
                        {transaction.id.slice(0, 8)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {hasMultiplePages || visibleTransactions.length > 0 ? (
              <div className="flex flex-col gap-3 border-t border-border/60 pt-3 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-xs text-muted-foreground">
                  Showing {showingRangeStart.toLocaleString()}–
                  {showingRangeEnd.toLocaleString()} of{" "}
                  {effectiveTotal.toLocaleString()} canonical transactions · Page{" "}
                  {(currentPage + 1).toLocaleString()} of{" "}
                  {totalPages.toLocaleString()}
                </p>
                {hasMultiplePages && onPageChange ? (
                  <div className="flex gap-2">
                    <Button
                      disabled={!canGoPrevious}
                      onClick={() => onPageChange(currentPage - 1)}
                      size="sm"
                      variant="outline"
                    >
                      <ChevronLeft aria-hidden="true" />
                      Previous
                    </Button>
                    <Button
                      disabled={!canGoNext}
                      onClick={() => onPageChange(currentPage + 1)}
                      size="sm"
                      variant="outline"
                    >
                      Next
                      <ChevronRight aria-hidden="true" />
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
