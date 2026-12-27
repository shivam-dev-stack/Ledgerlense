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
          'export function usePathname() { return "/settings"; } export function useRouter() { return { push() {}, replace() {} }; }',
      };
    }
    if (url === "virtual:clerk-nextjs") {
      return {
        format: "module",
        shortCircuit: true,
        source: `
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

const { SettingsContent } = await import(
  "../src/components/settings/settings-dashboard.tsx"
);

const READY_SETTINGS = {
  general: {
    application_name: "LedgerLens",
    application_version: "0.1.0",
    environment: null,
  },
  ai: {
    provider: "Google Gemini",
    api_key_configured: true,
    extraction_model: "gemini-3.5-flash-lite",
    investigation_model: "gemini-3.5-flash-lite",
    gemini_timeout_seconds: 30,
    investigation_timeout_seconds: 60,
    invoice_extraction_prompt_version: "invoice-v1",
  },
  processing: {
    supported_document_types: ["invoice_pdf", "bank_statement_csv"],
    supported_file_extensions: [".pdf", ".csv"],
    max_upload_size_bytes: 10 * 1024 * 1024,
    pdf_text_extraction_available: true,
    ocr_available: false,
    ai_extraction_enabled: true,
    invoice_total_tolerance: "0.01",
    investigation_max_findings: 10,
    investigation_max_tool_calls: 8,
  },
  storage: {
    storage_backend: "Local file storage",
    upload_storage_configured: true,
    data_retention_policy: null,
  },
};

test("SettingsContent renders General, AI, Processing, and Data & Storage from backend config without fake user/team controls", () => {
  const html = renderToStaticMarkup(
    React.createElement(SettingsContent, {
      state: {
        apiHealth: { status: "ready", data: { status: "ok" } },
        dbHealth: {
          status: "ready",
          data: { status: "ok", database: "ok" },
        },
        runtimeSettings: { status: "ready", data: READY_SETTINGS },
      },
    }),
  );

  assert.match(html, /General/);
  assert.match(html, /LedgerLens/);
  assert.match(html, /0\.1\.0/);
  assert.match(html, /AI Configuration/);
  assert.match(html, /Google Gemini/);
  assert.match(html, /gemini-3\.5-flash-lite/);
  assert.match(html, /Configured/);
  assert.match(html, /Processing Configuration/);
  assert.match(html, /Supplier invoice PDF \(\.pdf\)/);
  assert.match(html, /Bank statement CSV \(\.csv\)/);
  assert.match(html, /10 MiB/);
  assert.match(html, /OCR processing/);
  assert.match(html, /Not configured/);
  assert.match(html, /Data &amp; Storage/);
  assert.match(html, /Local file storage/);
  assert.match(html, /Connected/);
  assert.doesNotMatch(html, /Save changes/i);
  assert.doesNotMatch(html, /Invite member|Team members|Role-based/i);
});

test("SettingsContent distinguishes unconfigured Gemini key from unavailable services", () => {
  const unconfiguredHtml = renderToStaticMarkup(
    React.createElement(SettingsContent, {
      state: {
        apiHealth: { status: "ready", data: { status: "ok" } },
        dbHealth: {
          status: "ready",
          data: { status: "ok", database: "ok" },
        },
        runtimeSettings: {
          status: "ready",
          data: {
            ...READY_SETTINGS,
            ai: { ...READY_SETTINGS.ai, api_key_configured: false },
            processing: {
              ...READY_SETTINGS.processing,
              ai_extraction_enabled: false,
            },
          },
        },
      },
    }),
  );
  assert.match(unconfiguredHtml, /Set GEMINI_API_KEY in backend environment/);
  assert.match(unconfiguredHtml, /Not configured/);

  const degradedHtml = renderToStaticMarkup(
    React.createElement(SettingsContent, {
      onRetry: () => {},
      state: {
        apiHealth: { status: "ready", data: { status: "ok" } },
        dbHealth: { status: "error", message: "Database unavailable" },
        runtimeSettings: {
          status: "error",
          message: "Could not connect to the LedgerLens API.",
        },
      },
    }),
  );
  assert.match(degradedHtml, /role="alert"/);
  assert.match(degradedHtml, /Unavailable/);
  assert.match(degradedHtml, /Retry/);
});
