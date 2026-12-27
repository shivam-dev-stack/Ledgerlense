import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AuthApiBridge } from "@/components/auth/auth-api-bridge";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "LedgerLens | Financial operations",
    template: "%s | LedgerLens",
  },
  description:
    "Evidence-backed financial operations and investigation workspace.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  const signInUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_IN_URL || "/sign-in";
  const signUpUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_UP_URL || "/sign-up";
  const afterSignInUrl =
    process.env.NEXT_PUBLIC_CLERK_AFTER_SIGN_IN_URL || "/dashboard";
  const afterSignUpUrl =
    process.env.NEXT_PUBLIC_CLERK_AFTER_SIGN_UP_URL || "/dashboard";

  return (
    <ClerkProvider
      afterSignOutUrl={signInUrl}
      signInFallbackRedirectUrl={afterSignInUrl}
      signInUrl={signInUrl}
      signUpFallbackRedirectUrl={afterSignUpUrl}
      signUpUrl={signUpUrl}
    >
      <html lang="en" className="font-sans">
        <body className="min-h-screen">
          <AuthApiBridge />
          {children}
        </body>
      </html>
    </ClerkProvider>
  );
}
