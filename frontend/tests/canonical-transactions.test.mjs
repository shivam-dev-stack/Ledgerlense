import assert from "node:assert/strict";
import fs from "node:fs";
import { registerHooks } from "node:module";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const testsDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(testsDir, "..");
const srcRoot = path.join(frontendRoot, "src");

function resolveTsFile(candidate) {
  for (const ext of ["", ".tsx", ".ts"]) {
    const filePath = candidate + ext;
    if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
      return filePath;
    }
  }
  return null;
}

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "next/link") {
      return { shortCircuit: true, url: "virtual:next-link" };
    }
    if (specifier === "next/navigation") {
      return { shortCircuit: true, url: "virtual:next-navigation" };
    }
    if (specifier === "@clerk/nextjs") {
      return { shortCircuit: true, url: "virtual:clerk-nextjs" };
    }
    if (specifier.startsWith("@/")) {
      const target = resolveTsFile(path.join(srcRoot, specifier.slice(2)));
      if (target) {
        return { shortCircuit: true, url: pathToFileURL(target).href };
      }
    }
    if (
      (specifier.startsWith("./") || specifier.startsWith("../")) &&
      context.parentURL?.startsWith("file://")
    ) {
      const parentDir = path.dirname(fileURLToPath(context.parentURL));
      const target = resolveTsFile(path.resolve(parentDir, specifier));
      if (target) {
        return { shortCircuit: true, url: pathToFileURL(target).href };
      }
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === "virtual:next-link") {
      return {
        format: "module",
        shortCircuit: true,
        source: "export default function Link() { return null; }",
      };
    }
    if (url === "virtual:next-navigation") {
      return {
        format: "module",
        shortCircuit: true,
        source:
          'export function usePathname() { return "/"; } export function useRouter() { return { push() {}, replace() {} }; } export function useParams() { return {}; } export function redirect() {}',
      };
    }
    if (url === "virtual:clerk-nextjs") {
      globalThis.__ledgerlensTestReact = React;
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const React = globalThis.__ledgerlensTestReact;
          export function UserButton() { return null; }
          export function useUser() { return { isLoaded: true, isSignedIn: true, user: null }; }
          export function useAuth() { return { isLoaded: true, isSignedIn: true, getToken: async () => null }; }
          export function useClerk() { return { signOut: async () => {} }; }
        `,
      };
    }
    if (url.endsWith(".ts") || url.endsWith(".tsx")) {
      const filename = fileURLToPath(url);
      const source = fs.readFileSync(filename, "utf8");
      const output = ts.transpileModule(source, {
        fileName: filename,
        compilerOptions: {
          module: ts.ModuleKind.ESNext,
          target: ts.ScriptTarget.ES2022,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
      });
      return {
        format: "module",
        shortCircuit: true,
        source: output.outputText,
      };
    }
    return nextLoad(url, context);
  },
});

const { CanonicalTransactionsCard, CANONICAL_TRANSACTIONS_PAGE_SIZE } =
  await import("../src/components/documents/canonical-transactions-card.tsx");
const { CsvExtractionCard, CSV_ROWS_PAGE_SIZE } = await import(
  "../src/components/documents/document-extraction-detail.tsx"
);

const SAMPLE_TRANSACTIONS = [
  {
    id: "11111111-1111-1111-1111-111111111111",
    transaction_date: "2026-03-11",
    description: "Supplier payout Asterline",
    reference_number: "UTR-9001",
    direction: "debit",
    amount: "14018.60",
    currency: "INR",
    source_document_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    extraction_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    source_row_number: 2,
    created_at: "2026-03-12T10:00:00Z",
  },
  {
    id: "22222222-2222-2222-2222-222222222222",
    transaction_date: "2026-03-12",
    description: "Vendor refund credit",
    reference_number: "REF-502",
    direction: "credit",
    amount: "250.00",
    currency: "USD",
    source_document_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    extraction_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    source_row_number: 3,
    created_at: "2026-03-12T10:05:00Z",
  },
];

function buildSampleTransactions(count) {
  return Array.from({ length: count }, (_, index) => {
    const seq = String(index + 1).padStart(4, "0");
    return {
      id: `00000000-0000-0000-0000-${String(index + 1).padStart(12, "0")}`,
      transaction_date: "2026-03-11",
      description: `Vendor payment ${seq}`,
      reference_number: `UTR-${seq}`,
      direction: index % 2 === 0 ? "debit" : "credit",
      amount: `${100 + index}.50`,
      currency: "INR",
      source_document_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      extraction_id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
      source_row_number: index + 2,
      created_at: "2026-03-12T10:00:00Z",
    };
  });
}

function buildSampleCsvRows(count) {
  return Array.from({ length: count }, (_, index) => {
    const seq = String(index + 1).padStart(3, "0");
    return {
      source_row_number: index + 2,
      transaction_date: "2026-03-11",
      description: `CSV-DESC-${seq}`,
      reference_number: `CSV-REF-${seq}`,
      direction: index % 2 === 0 ? "debit" : "credit",
      amount: `${200 + index}.25`,
      currency: "INR",
      status: "parsed",
      errors: [],
    };
  });
}

test("renders canonical bank transactions with date, description, reference, direction, amount, currency, and count", () => {
  const html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: SAMPLE_TRANSACTIONS,
      total: 2,
      isLoading: false,
      error: null,
    }),
  );

  assert.match(html, /Canonical bank transactions/);
  assert.match(html, /2 canonical bank transactions linked to this document\./);
  assert.match(html, /2 records/);
  assert.match(html, /Supplier payout Asterline/);
  assert.match(html, /UTR-9001/);
  assert.match(html, /Debit/);
  assert.match(html, /INR/);
  assert.match(html, /Vendor refund credit/);
  assert.match(html, /REF-502/);
  assert.match(html, /Credit/);
  assert.match(html, /USD/);
  assert.match(html, /14[,.]018\.60|14018\.60/);
  assert.match(html, /250\.00/);
  assert.match(html, /2026/);
});

test("paginates canonical bank transactions at 50 rows per page without rendering off-page rows", () => {
  assert.equal(CANONICAL_TRANSACTIONS_PAGE_SIZE, 50);
  const allTransactions = buildSampleTransactions(120);

  const page1Html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: allTransactions,
      total: 120,
      page: 0,
      isLoading: false,
      error: null,
      onPageChange: () => {},
    }),
  );

  assert.match(page1Html, /Showing 1[–-]50 of 120 canonical transactions/);
  assert.match(page1Html, /Page 1 of 3/);
  assert.equal((page1Html.match(/<tr class="border-t/g) ?? []).length, 50);
  assert.match(page1Html, /UTR-0001/);
  assert.match(page1Html, /UTR-0050/);
  assert.doesNotMatch(page1Html, /UTR-0051/);
  assert.doesNotMatch(page1Html, /UTR-0120/);
  assert.match(page1Html, /Previous/);
  assert.match(page1Html, /Next/);

  const page2Html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: allTransactions,
      total: 120,
      page: 1,
      isLoading: false,
      error: null,
      onPageChange: () => {},
    }),
  );

  assert.match(page2Html, /Showing 51[–-]100 of 120 canonical transactions/);
  assert.match(page2Html, /Page 2 of 3/);
  assert.equal((page2Html.match(/<tr class="border-t/g) ?? []).length, 50);
  assert.match(page2Html, /UTR-0051/);
  assert.match(page2Html, /UTR-0100/);
  assert.doesNotMatch(page2Html, /UTR-0050/);
  assert.doesNotMatch(page2Html, /UTR-0101/);

  const page3Html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: allTransactions,
      total: 120,
      page: 2,
      isLoading: false,
      error: null,
      onPageChange: () => {},
    }),
  );

  assert.match(page3Html, /Showing 101[–-]120 of 120 canonical transactions/);
  assert.match(page3Html, /Page 3 of 3/);
  assert.equal((page3Html.match(/<tr class="border-t/g) ?? []).length, 20);
  assert.match(page3Html, /UTR-0101/);
  assert.match(page3Html, /UTR-0120/);
  assert.doesNotMatch(page3Html, /UTR-0100/);
});

test("shows loading-more indicator when fetching additional transaction pages", () => {
  const html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: SAMPLE_TRANSACTIONS,
      total: 120,
      page: 0,
      isLoading: false,
      isLoadingMore: true,
      error: null,
      onPageChange: () => {},
    }),
  );

  assert.match(html, /Loading canonical transactions for the next page/);
});

test("paginates extracted CSV rows at 50 rows per page and preserves empty state", () => {
  assert.equal(CSV_ROWS_PAGE_SIZE, 50);
  const allRows = buildSampleCsvRows(120);

  const page1Html = renderToStaticMarkup(
    React.createElement(CsvExtractionCard, {
      columnMapping: { date: "Date", description: "Description" },
      rows: allRows,
      initialPage: 0,
    }),
  );

  assert.match(page1Html, /Extracted bank statement rows \(120\)/);
  assert.match(page1Html, /Showing 1[–-]50 of 120 extracted rows/);
  assert.match(page1Html, /Page 1 of 3/);
  assert.equal((page1Html.match(/<tr class="border-t/g) ?? []).length, 50);
  assert.match(page1Html, /CSV-DESC-001/);
  assert.match(page1Html, /CSV-DESC-050/);
  assert.doesNotMatch(page1Html, /CSV-DESC-051/);
  assert.doesNotMatch(page1Html, /CSV-DESC-120/);

  const page2Html = renderToStaticMarkup(
    React.createElement(CsvExtractionCard, {
      columnMapping: { date: "Date", description: "Description" },
      rows: allRows,
      initialPage: 1,
    }),
  );

  assert.match(page2Html, /Showing 51[–-]100 of 120 extracted rows/);
  assert.match(page2Html, /Page 2 of 3/);
  assert.equal((page2Html.match(/<tr class="border-t/g) ?? []).length, 50);
  assert.match(page2Html, /CSV-DESC-051/);
  assert.match(page2Html, /CSV-DESC-100/);
  assert.doesNotMatch(page2Html, /CSV-DESC-050/);
  assert.doesNotMatch(page2Html, /CSV-DESC-101/);

  const emptyHtml = renderToStaticMarkup(
    React.createElement(CsvExtractionCard, {
      columnMapping: {},
      rows: [],
    }),
  );
  assert.match(emptyHtml, /No CSV rows extracted/);
});

test("renders empty state when no canonical bank transactions exist", () => {
  const html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: [],
      total: 0,
      isLoading: false,
      error: null,
    }),
  );

  assert.match(html, /No canonical transactions yet/);
  assert.match(html, /0 canonical bank transactions linked to this document\./);
});

test("renders loading and error states cleanly", () => {
  const loadingHtml = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: [],
      total: 0,
      isLoading: true,
      error: null,
    }),
  );
  assert.match(loadingHtml, /Loading canonical bank transactions/);

  const errorHtml = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: [],
      total: 0,
      isLoading: false,
      error: "Transaction service unavailable",
      onRetry: () => {},
    }),
  );
  assert.match(errorHtml, /role="alert"/);
  assert.match(errorHtml, /Transaction service unavailable/);
  assert.match(errorHtml, /Retry/);
});
