"use client";

import { ClerkFailed, ClerkLoaded, ClerkLoading } from "@clerk/nextjs";
import { AlertCircle, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Card, CardContent } from "@/components/ui/card";

export function AuthShell({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-background px-4 py-12">
      <div className="mb-8 flex flex-col items-center text-center">
        <div className="mb-4 flex size-12 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-sm">
          <ShieldCheck aria-hidden="true" className="size-6" />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">
          {title}
        </h1>
        <p className="mt-1.5 max-w-md text-sm text-muted-foreground">
          {description}
        </p>
      </div>

      <div className="w-full max-w-[420px]">
        <ClerkLoading>
          <Card className="border-border/80 bg-card shadow-sm">
            <CardContent className="space-y-4 p-6">
              <div className="h-6 w-2/3 animate-pulse rounded bg-muted" />
              <div className="h-10 animate-pulse rounded bg-muted" />
              <div className="h-10 animate-pulse rounded bg-muted" />
              <div className="h-10 animate-pulse rounded bg-muted" />
            </CardContent>
          </Card>
        </ClerkLoading>

        <ClerkFailed>
          <Card className="border-destructive/30 bg-card shadow-sm">
            <CardContent className="flex items-start gap-3 p-5 text-sm text-destructive">
              <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <div>
                <p className="font-medium">Authentication service unavailable</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Verify your Clerk publishable key configuration and reload the page.
                </p>
              </div>
            </CardContent>
          </Card>
        </ClerkFailed>

        <ClerkLoaded>{children}</ClerkLoaded>
      </div>

      <p className="mt-8 text-center text-xs text-muted-foreground">
        LedgerLens financial investigation workspace · Evidence-first audit trail
      </p>
    </div>
  );
}
