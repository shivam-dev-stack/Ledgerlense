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

const { AnomalyDetectionRunCard, RunAnomalyDetectionButton } = await import(
  "../src/components/anomalies/detection-run-summary.tsx"
);

const SAMPLE_RUN = {
  id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  status: "completed",
  rule_set_version: "deterministic-v1",
  started_at: "2026-12-04T16:30:00Z",
  completed_at: "2026-12-04T16:30:02Z",
  summary: {
    finding_count: 14,
    new_findings: 12,
    previously_detected_findings: 2,
    dismissed_findings_preserved: 1,
    findings_by_type: {
      unmatched_payment: 14,
    },
    rule_skips: {
      unusual_payment: {
        status: "insufficient_history",
        minimum_prior_payments: 8,
        vendors_with_insufficient_history: 1,
        reason:
          "At least 8 prior allocated debit payments in the same currency are required per vendor.",
      },
    },
  },
  error_details: null,
};

test("RunAnomalyDetectionButton disables duplicate clicks while active", () => {
  const idleHtml = renderToStaticMarkup(
    React.createElement(RunAnomalyDetectionButton, {
      isRunning: false,
      onRun: () => {},
    }),
  );
  assert.match(idleHtml, /Run anomaly detection/);
  assert.doesNotMatch(idleHtml, /disabled=""/);

  const runningHtml = renderToStaticMarkup(
    React.createElement(RunAnomalyDetectionButton, {
      isRunning: true,
      onRun: () => {},
    }),
  );
  assert.match(runningHtml, /Running detection/);
  assert.match(runningHtml, /disabled=""/);
});

test("AnomalyDetectionRunCard displays status, findings count, and rule_skips", () => {
  const html = renderToStaticMarkup(
    React.createElement(AnomalyDetectionRunCard, {
      latestRun: SAMPLE_RUN,
      isLoading: false,
      isRunning: false,
      error: null,
    }),
  );

  assert.match(html, /Latest anomaly detection run/);
  assert.match(html, /Completed/);
  assert.match(html, /14 findings/);
  assert.match(html, /deterministic-v1/);
  assert.match(html, /Unusual Payment/);
  assert.match(html, /Insufficient History/);
  assert.match(
    html,
    /At least 8 prior allocated debit payments in the same currency are required per vendor\./,
  );
});

test("AnomalyDetectionRunCard renders empty, loading, and error states cleanly", () => {
  const loadingHtml = renderToStaticMarkup(
    React.createElement(AnomalyDetectionRunCard, {
      latestRun: null,
      isLoading: true,
      isRunning: false,
      error: null,
    }),
  );
  assert.match(loadingHtml, /Loading latest anomaly detection run/);

  const emptyHtml = renderToStaticMarkup(
    React.createElement(AnomalyDetectionRunCard, {
      latestRun: null,
      isLoading: false,
      isRunning: false,
      error: null,
    }),
  );
  assert.match(emptyHtml, /No anomaly detection runs yet/);

  const errorHtml = renderToStaticMarkup(
    React.createElement(AnomalyDetectionRunCard, {
      latestRun: null,
      isLoading: false,
      isRunning: false,
      error: "Anomaly service unavailable",
      onRetry: () => {},
    }),
  );
  assert.match(errorHtml, /role="alert"/);
  assert.match(errorHtml, /Anomaly service unavailable/);
  assert.match(errorHtml, /Retry/);
});
