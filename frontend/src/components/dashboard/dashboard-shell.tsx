"use client";

import { useAuth } from "@clerk/nextjs";
import { AlertCircle } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Header } from "@/components/dashboard/header";
import { Sidebar } from "@/components/dashboard/sidebar";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

export function DashboardShell({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { isLoaded, isSignedIn } = useAuth();
  const signInUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_IN_URL || "/sign-in";

  return (
    <div className="min-h-screen">
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="min-h-screen md:pl-[248px]">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <main className="mx-auto w-full max-w-[1500px] px-4 py-7 sm:px-7 lg:px-9 lg:py-9">
          {!isLoaded ? (
            <div
              aria-label="Verifying session"
              aria-live="polite"
              className="space-y-4 animate-pulse"
              role="status"
            >
              <span className="sr-only">Verifying session</span>
              <div className="h-14 max-w-sm rounded-lg bg-muted" />
              <div className="h-64 rounded-xl bg-muted" />
            </div>
          ) : !isSignedIn ? (
            <Card className="mx-auto mt-10 max-w-md border-border/80 bg-card">
              <CardContent className="flex flex-col items-start gap-3 p-6">
                <div className="flex items-center gap-2 text-sm font-medium text-foreground">
                  <AlertCircle aria-hidden="true" className="size-4 text-destructive" />
                  <span>Authentication required</span>
                </div>
                <p className="text-sm text-muted-foreground">
                  Sign in to view LedgerLens workspace records and investigations.
                </p>
                <Link
                  className={buttonVariants({ variant: "default" })}
                  href={signInUrl}
                >
                  Continue to sign in
                </Link>
              </CardContent>
            </Card>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
