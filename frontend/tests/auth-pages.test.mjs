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

const clerkState = {
  isLoaded: true,
  isSignedIn: true,
  user: {
    fullName: "Ada Lovelace",
    firstName: "Ada",
    primaryEmailAddress: { emailAddress: "ada@ledgerlens.example" },
  },
  getToken: async () => "mock-jwt-token",
  signOutCalls: [],
};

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
      globalThis.__ledgerlensTestReact = React;
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const React = globalThis.__ledgerlensTestReact;
          export default function Link({ href, children, ...props }) {
            return React.createElement("a", { href, ...props }, children);
          }
        `,
      };
    }
    if (url === "virtual:next-navigation") {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          export function usePathname() { return "/dashboard"; }
          export function useRouter() { return { push() {}, replace() {} }; }
        `,
      };
    }
    if (url === "virtual:clerk-nextjs") {
      globalThis.__ledgerlensTestReact = React;
      globalThis.__ledgerlensClerkTestState = clerkState;
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const React = globalThis.__ledgerlensTestReact;
          const state = () => globalThis.__ledgerlensClerkTestState;
          export function ClerkProvider({ children }) {
            return React.createElement("div", { "data-clerk-provider": "true" }, children);
          }
          export function ClerkLoading({ children }) {
            return state().isLoaded ? null : React.createElement(React.Fragment, null, children);
          }
          export function ClerkLoaded({ children }) {
            return state().isLoaded ? React.createElement(React.Fragment, null, children) : null;
          }
          export function ClerkFailed() {
            return null;
          }
          export function SignIn(props) {
            return React.createElement("div", {
              "data-clerk-signin": "true",
              "data-path": props.path,
              "data-fallback-redirect-url": props.fallbackRedirectUrl,
              "data-signup-url": props.signUpUrl,
            });
          }
          export function SignUp(props) {
            return React.createElement("div", {
              "data-clerk-signup": "true",
              "data-path": props.path,
              "data-fallback-redirect-url": props.fallbackRedirectUrl,
              "data-signin-url": props.signInUrl,
            });
          }
          export function UserButton() {
            return React.createElement("span", { "data-clerk-user-button": "true" }, "Avatar");
          }
          export function useUser() {
            const s = state();
            return { isLoaded: s.isLoaded, isSignedIn: s.isSignedIn, user: s.user };
          }
          export function useAuth() {
            const s = state();
            return { isLoaded: s.isLoaded, isSignedIn: s.isSignedIn, getToken: s.getToken };
          }
          export function useClerk() {
            const s = state();
            return {
              signOut: async (options) => {
                s.signOutCalls.push(options);
              },
            };
          }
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

const { default: SignInPage } = await import(
  "../src/app/sign-in/[[...sign-in]]/page.tsx"
);
const { default: SignUpPage } = await import(
  "../src/app/sign-up/[[...sign-up]]/page.tsx"
);
const { Header } = await import("../src/components/dashboard/header.tsx");
const { DashboardShell } = await import(
  "../src/components/dashboard/dashboard-shell.tsx"
);
const {
  isExactAuthEntryPath,
  isPublicRoutePath,
  shouldProtectRoute,
} = await import("../src/lib/route-protection.ts");
const {
  getAuthenticatedUser,
  setAuthReadyPromise,
  setAuthTokenProvider,
} = await import("../src/lib/api-client.ts");

test("sign-in and sign-up pages render Clerk flows with dashboard redirects", () => {
  clerkState.isLoaded = true;
  const signInHtml = renderToStaticMarkup(React.createElement(SignInPage));
  assert.match(signInHtml, /Sign in to LedgerLens/);
  assert.match(signInHtml, /Google account/);
  assert.match(signInHtml, /data-clerk-signin="true"/);
  assert.match(signInHtml, /data-path="\/sign-in"/);
  assert.match(signInHtml, /data-fallback-redirect-url="\/dashboard"/);
  assert.match(signInHtml, /data-signup-url="\/sign-up"/);

  const signUpHtml = renderToStaticMarkup(React.createElement(SignUpPage));
  assert.match(signUpHtml, /Create your LedgerLens account/);
  assert.match(signUpHtml, /Google OAuth/);
  assert.match(signUpHtml, /data-clerk-signup="true"/);
  assert.match(signUpHtml, /data-path="\/sign-up"/);
  assert.match(signUpHtml, /data-fallback-redirect-url="\/dashboard"/);
  assert.match(signUpHtml, /data-signin-url="\/sign-in"/);
});

test("route protection keeps auth pages public and protects application pages", () => {
  assert.equal(isPublicRoutePath("/sign-in"), true);
  assert.equal(isPublicRoutePath("/sign-in/sso-callback"), true);
  assert.equal(isPublicRoutePath("/sign-up"), true);
  assert.equal(isExactAuthEntryPath("/sign-in"), true);
  assert.equal(isExactAuthEntryPath("/sign-in/sso-callback"), false);

  assert.equal(shouldProtectRoute("/dashboard"), true);
  assert.equal(shouldProtectRoute("/documents/123"), true);
  assert.equal(shouldProtectRoute("/reconciliation"), true);
  assert.equal(shouldProtectRoute("/anomalies"), true);
  assert.equal(shouldProtectRoute("/investigations"), true);
  assert.equal(shouldProtectRoute("/settings"), true);
  assert.equal(shouldProtectRoute("/sign-in"), false);
  assert.equal(shouldProtectRoute("/sign-up"), false);
  assert.equal(shouldProtectRoute("/backend/documents"), false);
});

test("header and shell show authenticated user, loading state, and sign-in gate", () => {
  clerkState.isLoaded = true;
  clerkState.isSignedIn = true;
  const headerHtml = renderToStaticMarkup(
    React.createElement(Header, { onMenuClick() {} }),
  );
  assert.match(headerHtml, /Ada Lovelace/);
  assert.match(headerHtml, /ada@ledgerlens\.example/);
  assert.match(headerHtml, /data-clerk-user-button="true"/);
  assert.match(headerHtml, /Sign out/);

  const authenticatedShell = renderToStaticMarkup(
    React.createElement(
      DashboardShell,
      null,
      React.createElement("div", null, "Protected Workspace Body"),
    ),
  );
  assert.match(authenticatedShell, /Protected Workspace Body/);

  clerkState.isSignedIn = false;
  clerkState.user = null;
  const unauthShell = renderToStaticMarkup(
    React.createElement(
      DashboardShell,
      null,
      React.createElement("div", null, "Protected Workspace Body"),
    ),
  );
  assert.doesNotMatch(unauthShell, /Protected Workspace Body/);
  assert.match(unauthShell, /Authentication required/);
  assert.match(unauthShell, /href="\/sign-in"/);

  clerkState.isLoaded = false;
  const loadingHeader = renderToStaticMarkup(
    React.createElement(Header, { onMenuClick() {} }),
  );
  assert.match(loadingHeader, /Loading user profile/);
});

test("api client awaits session readiness and injects bearer token", async () => {
  const previousApiUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
  const previousFetch = globalThis.fetch;
  process.env.NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000";

  let seenUrl = "";
  let seenAuth = "";
  setAuthReadyPromise(Promise.resolve());
  setAuthTokenProvider(async () => "clerk_jwt_for_tests");

  globalThis.fetch = async (url, init) => {
    seenUrl = String(url);
    const headers = new Headers(init?.headers);
    seenAuth = headers.get("Authorization") || "";
    return new Response(
      JSON.stringify({
        id: "11111111-1111-1111-1111-111111111111",
        clerk_user_id: "user_123",
        email: "ada@ledgerlens.example",
        first_name: "Ada",
        last_name: "Lovelace",
        image_url: null,
        is_active: true,
        created_at: "2026-12-27T12:00:00Z",
        updated_at: "2026-12-27T12:00:00Z",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };

  try {
    const me = await getAuthenticatedUser();
    assert.equal(seenUrl, "/backend/auth/me");
    assert.equal(seenAuth, "Bearer clerk_jwt_for_tests");
    assert.equal(me.clerk_user_id, "user_123");
  } finally {
    setAuthTokenProvider(null);
    setAuthReadyPromise(null);
    globalThis.fetch = previousFetch;
    if (previousApiUrl === undefined) {
      delete process.env.NEXT_PUBLIC_API_BASE_URL;
    } else {
      process.env.NEXT_PUBLIC_API_BASE_URL = previousApiUrl;
    }
  }
});
