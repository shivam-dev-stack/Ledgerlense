"use client";

import { Bell, Menu, Search } from "lucide-react";
import { usePathname } from "next/navigation";
import { Button } from "@/components/ui/button";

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

      <div className="flex items-center gap-2">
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
        <div
          aria-label="LedgerLens workspace"
          className="ml-1 flex size-8 items-center justify-center rounded-full bg-emerald-100 text-xs font-semibold text-emerald-800"
          title="LedgerLens workspace"
        >
          LL
        </div>
      </div>
    </header>
  );
}
