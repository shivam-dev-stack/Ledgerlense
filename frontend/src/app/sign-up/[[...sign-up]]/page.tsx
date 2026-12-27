import { SignUp } from "@clerk/nextjs";
import type { Metadata } from "next";
import { AuthShell } from "@/components/auth/auth-shell";

export const metadata: Metadata = {
  title: "Create account",
};

export default function SignUpPage() {
  const signInUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_IN_URL || "/sign-in";
  const afterSignUpUrl =
    process.env.NEXT_PUBLIC_CLERK_AFTER_SIGN_UP_URL || "/dashboard";

  return (
    <AuthShell
      description="Create your LedgerLens operator account using email and password or Google OAuth."
      title="Create your LedgerLens account"
    >
      <div className="flex justify-center">
        <SignUp
          appearance={{
            variables: {
              colorPrimary: "#1b7a52",
              borderRadius: "0.75rem",
            },
          }}
          fallbackRedirectUrl={afterSignUpUrl}
          path="/sign-up"
          routing="path"
          signInUrl={signInUrl}
        />
      </div>
    </AuthShell>
  );
}
