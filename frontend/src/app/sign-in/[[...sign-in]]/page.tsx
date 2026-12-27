import { SignIn } from "@clerk/nextjs";
import type { Metadata } from "next";
import { AuthShell } from "@/components/auth/auth-shell";

export const metadata: Metadata = {
  title: "Sign in",
};

export default function SignInPage() {
  const signUpUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_UP_URL || "/sign-up";
  const afterSignInUrl =
    process.env.NEXT_PUBLIC_CLERK_AFTER_SIGN_IN_URL || "/dashboard";

  return (
    <AuthShell
      description="Sign in with your email and password or Google account to access LedgerLens investigations."
      title="Sign in to LedgerLens"
    >
      <div className="flex justify-center">
        <SignIn
          appearance={{
            variables: {
              colorPrimary: "#1b7a52",
              borderRadius: "0.75rem",
            },
          }}
          fallbackRedirectUrl={afterSignInUrl}
          path="/sign-in"
          routing="path"
          signUpUrl={signUpUrl}
        />
      </div>
    </AuthShell>
  );
}
