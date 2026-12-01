"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  FileText,
  LayoutDashboard,
  Landmark,
  SearchCheck,
  Settings2,
  ShieldCheck,
  X,
} from "lucide-react";

const navigation = [
  { label: "Overview", href: "/dashboard", icon: LayoutDashboard },
  { label: "Documents", href: "/documents", icon: FileText },
  { label: "Reconciliation", href: "/reconciliation", icon: Landmark },
  { label: "Anomalies", href: "/anomalies", icon: Activity },
  { label: "Investigations", href: "/investigations", icon: SearchCheck },
  { label: "Settings", href: "/settings", icon: Settings2 },
];

type SidebarProps = {
  isOpen: boolean;
  onClose: () => void;
};

export function Sidebar({ isOpen, onClose }: SidebarProps) {
  const pathname = usePathname();

  return (
    <>
      {isOpen ? (
        <button
          aria-label="Close navigation menu"
          className="fixed inset-0 z-30 bg-slate-950/30 md:hidden"
          onClick={onClose}
          type="button"
        />
      ) : null}
      <aside
        aria-label="Main navigation"
        className={`fixed inset-y-0 left-0 z-40 flex w-[248px] flex-col border-r border-sidebar-border bg-sidebar transition-transform duration-200 md:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-[72px] items-center justify-between border-b border-sidebar-border px-6">
          <Link
            className="flex items-center gap-2.5 rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring"
            href="/dashboard"
            onClick={onClose}
          >
            <span className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <ShieldCheck aria-hidden="true" className="size-[18px]" />
            </span>
            <span className="text-[15px] font-semibold tracking-tight">
              Ledger<span className="text-primary">Lens</span>
            </span>
          </Link>
          <button
            aria-label="Close navigation menu"
            className="rounded-md p-1.5 text-muted-foreground hover:bg-muted md:hidden"
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" className="size-5" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-6">
          <p className="px-3 pb-2 text-[10px] font-semibold tracking-[0.13em] text-muted-foreground uppercase">
            Workspace
          </p>
          {navigation.map(({ label, href, icon: Icon }) => {
            const active =
              href === "/dashboard"
                ? pathname === href
                : pathname.startsWith(href);
            return (
              <Link
                aria-current={active ? "page" : undefined}
                className={`flex h-10 items-center gap-3 rounded-lg px-3 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                  active
                    ? "bg-emerald-50 font-medium text-primary"
                    : "text-slate-600 hover:bg-muted hover:text-foreground"
                }`}
                href={href}
                key={href}
                onClick={onClose}
              >
                <Icon aria-hidden="true" className="size-[17px]" />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-sidebar-border p-4">
          <div className="rounded-xl bg-muted/75 p-3.5">
            <p className="text-xs font-semibold text-foreground">
              Evidence first
            </p>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
              Findings are review candidates, not fraud verdicts.
            </p>
          </div>
          <p className="mt-4 px-1 text-[11px] text-muted-foreground">
            LedgerLens workspace
          </p>
        </div>
      </aside>
    </>
  );
}
