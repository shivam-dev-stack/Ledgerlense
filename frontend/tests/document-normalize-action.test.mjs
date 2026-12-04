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

const { DocumentNormalizeAction, getNormalizeActionState } = await import(
  "../src/components/documents/document-normalize-action.tsx"
);

const COMPLETED_EXTRACTION = {
  id: "ext-1",
  extraction_status: "completed",
  extraction_version: 1,
};

const PARTIAL_EXTRACTION = {
  id: "ext-2",
  extraction_status: "partial",
  extraction_version: 2,
};

test("always renders Normalize button and disables it with explanation for non-eligible statuses", () => {
  for (const [status, expectedReason] of [
    ["uploaded", "Extract text before normalizing."],
    [
      "queued",
      "Document is queued; extraction must complete before normalizing.",
    ],
    ["processing", "Wait for document extraction to finish."],
    ["failed", "Extraction must succeed before normalizing."],
  ]) {
    const state = getNormalizeActionState(
      { processing_status: status },
      COMPLETED_EXTRACTION,
    );
    assert.equal(state.canNormalize, false);
    assert.equal(state.reason, expectedReason);

    const html = renderToStaticMarkup(
      React.createElement(DocumentNormalizeAction, {
        document: { id: "doc-1", processing_status: status },
        latestExtraction: COMPLETED_EXTRACTION,
        onNormalize: () => {},
      }),
    );
    assert.match(html, /Normalize/);
    assert.match(html, /disabled=""/);
    assert.ok(html.includes(expectedReason));
  }
});

test("enables Normalize only when processing_status is completed and extraction is completed or partial", () => {
  for (const extraction of [COMPLETED_EXTRACTION, PARTIAL_EXTRACTION]) {
    const state = getNormalizeActionState(
      { processing_status: "completed" },
      extraction,
    );
    assert.equal(state.canNormalize, true);
    assert.equal(state.reason, null);

    const html = renderToStaticMarkup(
      React.createElement(DocumentNormalizeAction, {
        document: { id: "doc-1", processing_status: "completed" },
        latestExtraction: extraction,
        onNormalize: () => {},
      }),
    );
    assert.match(html, /Normalize/);
    assert.doesNotMatch(html, /disabled=""/);
  }

  for (const extractionStatus of ["awaiting_ai", "needs_ocr", "failed"]) {
    const state = getNormalizeActionState(
      { processing_status: "completed" },
      { id: "ext-bad", extraction_status: extractionStatus, extraction_version: 1 },
    );
    assert.equal(state.canNormalize, false);
    assert.match(state.reason ?? "", /completed or partial/i);
  }

  const missingExtractionState = getNormalizeActionState(
    { processing_status: "completed" },
    undefined,
  );
  assert.equal(missingExtractionState.canNormalize, false);
});

test("prevents duplicate clicks while normalizing and renders normalized, already-normalized, and skipped states", () => {
  const normalizingHtml = renderToStaticMarkup(
    React.createElement(DocumentNormalizeAction, {
      document: { id: "doc-1", processing_status: "completed" },
      latestExtraction: COMPLETED_EXTRACTION,
      isNormalizing: true,
      onNormalize: () => {},
    }),
  );
  assert.match(normalizingHtml, /Normalizing…/);
  assert.match(normalizingHtml, /disabled=""/);

  const createdHtml = renderToStaticMarkup(
    React.createElement(DocumentNormalizeAction, {
      document: { id: "doc-1", processing_status: "completed" },
      latestExtraction: COMPLETED_EXTRACTION,
      normalizationResult: {
        document_id: "doc-1",
        extraction_id: "ext-1",
        extraction_version: 1,
        document_type: "invoice_pdf",
        created_count: 1,
        existing_count: 0,
        skipped_count: 0,
        results: [
          {
            source_row_number: null,
            canonical_record_id: "inv-1",
            status: "created",
            errors: [],
            duplicate_invoice_ids: ["inv-0", "inv-1"],
          },
        ],
      },
      onNormalize: () => {},
    }),
  );
  assert.match(createdHtml, /Normalized/);
  assert.match(createdHtml, /v1 · 1 created, 0 existing, 0 skipped/);
  assert.match(createdHtml, /Duplicate invoice number detected/);

  const alreadyPersistedHtml = renderToStaticMarkup(
    React.createElement(DocumentNormalizeAction, {
      document: { id: "doc-1", processing_status: "completed" },
      latestExtraction: COMPLETED_EXTRACTION,
      isPersistedNormalized: true,
      onNormalize: () => {},
    }),
  );
  assert.match(alreadyPersistedHtml, /Already normalized/);
  assert.match(alreadyPersistedHtml, /Canonical records stored for version 1\./);

  const skippedHtml = renderToStaticMarkup(
    React.createElement(DocumentNormalizeAction, {
      document: { id: "doc-1", processing_status: "completed" },
      latestExtraction: PARTIAL_EXTRACTION,
      normalizationResult: {
        document_id: "doc-1",
        extraction_id: "ext-2",
        extraction_version: 2,
        document_type: "invoice_pdf",
        created_count: 0,
        existing_count: 0,
        skipped_count: 1,
        results: [
          {
            source_row_number: null,
            canonical_record_id: null,
            status: "skipped",
            errors: ["Required invoice field is missing: invoice_number"],
            duplicate_invoice_ids: [],
          },
        ],
      },
      onNormalize: () => {},
    }),
  );
  assert.match(skippedHtml, /Skipped/);
  assert.match(skippedHtml, /Required invoice field is missing: invoice_number/);
});
