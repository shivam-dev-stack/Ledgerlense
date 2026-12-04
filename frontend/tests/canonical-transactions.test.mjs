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

const { CanonicalTransactionsCard } = await import(
  "../src/components/documents/canonical-transactions-card.tsx"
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

test("renders pagination control when total exceeds loaded transactions", () => {
  const html = renderToStaticMarkup(
    React.createElement(CanonicalTransactionsCard, {
      transactions: SAMPLE_TRANSACTIONS,
      total: 25,
      isLoading: false,
      error: null,
      onLoadMore: () => {},
    }),
  );

  assert.match(html, /Showing 2 of 25 canonical transactions/);
  assert.match(html, /Load more transactions/);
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
