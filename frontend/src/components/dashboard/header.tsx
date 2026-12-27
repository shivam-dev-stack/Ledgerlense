"use client";

import { UserButton, useClerk, useUser } from "@clerk/nextjs";
import { Bell, LoaderCircle, LogOut, Menu, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Button, buttonVariants } from "@/components/ui/button";

const pageNames: Record<string, string> = {
  "/dashboard": "Overview",
  "/documents": "Documents",
  "/reconciliation": "Reconciliation",
  "/anomalies": "Anomalies",
  "/investigations": "Investigations",
  "/settings": "Settings",
};

type HeaderProps = {
  onMenuClick: () => void;
};

export function Header({ onMenuClick }: HeaderProps) {
  const pathname = usePathname();
  const { isLoaded, isSignedIn, user } = useUser();
  const { signOut } = useClerk();
  const [signingOut, setSigningOut] = useState(false);

  const primaryEmail = user?.primaryEmailAddress?.emailAddress ?? "";
  const displayName =
    user?.fullName || user?.firstName || primaryEmail || "Authenticated user";
  const signInUrl = process.env.NEXT_PUBLIC_CLERK_SIGN_IN_URL || "/sign-in";

  async function handleSignOut() {
    setSigningOut(true);
    try {
      await signOut({ redirectUrl: signInUrl });
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <header className="sticky top-0 z-20 flex h-[72px] items-center justify-between border-b border-border/80 bg-background/95 px-4 backdrop-blur-sm sm:px-7 lg:px-9">
      <div className="flex items-center gap-3">
        <Button
          aria-label="Open navigation menu"
          className="md:hidden"
          onClick={onMenuClick}
          size="icon"
          variant="ghost"
        >
          <Menu aria-hidden="true" />
        </Button>
        <div className="hidden items-center gap-2 text-sm text-muted-foreground sm:flex">
          <span>Workspace</span>
          <span aria-hidden="true" className="text-slate-300">/</span>
          <span className="font-medium text-foreground">
            {pageNames[pathname] ?? "Workspace"}
          </span>
        </div>
        <span className="text-sm font-medium sm:hidden">LedgerLens</span>
      </div>

      <div className="flex items-center gap-2 sm:gap-3">
        <Button
          aria-label="Search is not available in this preview"
          className="hidden text-muted-foreground sm:inline-flex"
          disabled
          variant="outline"
        >
          <Search aria-hidden="true" />
          <span className="ml-1 mr-8 font-normal">Search</span>
          <kbd className="rounded border bg-muted px-1.5 py-0.5 text-[10px]">
            Ctrl K
          </kbd>
        </Button>
        <Button
          aria-label="Notifications are not available in this preview"
          className="text-muted-foreground"
          disabled
          size="icon"
          variant="ghost"
        >
          <Bell aria-hidden="true" />
        </Button>

        {!isLoaded ? (
          <div
            aria-label="Loading user profile"
            className="flex items-center gap-2 pl-1"
            role="status"
          >
            <div className="hidden h-4 w-24 animate-pulse rounded bg-muted lg:block" />
            <div className="size-8 animate-pulse rounded-full bg-muted" />
          </div>
        ) : isSignedIn ? (
          <div className="flex items-center gap-2.5 border-l border-border/70 pl-2.5 sm:pl-3">
            <div className="hidden text-right lg:block">
              <p className="max-w-[160px] truncate text-xs font-medium text-foreground">
                {displayName}
              </p>
              {primaryEmail && primaryEmail !== displayName ? (
                <p className="max-w-[160px] truncate text-[11px] text-muted-foreground">
                  {primaryEmail}
                </p>
              ) : null}
            </div>
            <UserButton />
            <Button
              aria-label="Sign out"
              disabled={signingOut}
              onClick={handleSignOut}
              size="sm"
              variant="ghost"
            >
              {signingOut ? (
                <LoaderCircle
                  aria-hidden="true"
                  className="size-4 animate-spin"
                />
              ) : (
                <LogOut aria-hidden="true" className="size-4" />
              )}
              <span className="hidden sm:inline">Sign out</span>
            </Button>
          </div>
        ) : (
          <Link
            className={buttonVariants({ size: "sm", variant: "outline" })}
            href={signInUrl}
          >
            Sign in
          </Link>
        )}
      </div>
    </header>
  );
}
