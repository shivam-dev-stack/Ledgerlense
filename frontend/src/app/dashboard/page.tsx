import Link from "next/link";
import {
  ArrowRight,
  ArrowUpRight,
  FileUp,
  SearchCheck,
  ShieldAlert,
} from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { MetricCard } from "@/components/dashboard/metric-card";
import { PageHeading } from "@/components/dashboard/page-heading";
import { StatusBadge } from "@/components/dashboard/status-badge";
import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  dashboardMetrics,
  recentFindings,
  recentInvestigations,
  reconciliationActivity,
} from "@/lib/mock-dashboard-data";

export default function DashboardPage() {
  return (
    <DashboardShell>
      <PageHeading
        description="A clear view of your financial records and items that may need a closer look."
        eyebrow="Wednesday, April 16, 2025"
        title="Good morning, Dana"
      />

      <section
        aria-label="Demo data notice"
        className="mb-6 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/70 px-4 py-3.5 text-sm text-sky-950"
      >
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-white text-sky-700">
          <ShieldAlert aria-hidden="true" className="size-4" />
        </span>
        <p className="leading-relaxed">
          <span className="font-semibold">Demo workspace.</span> Dashboard
          figures below are synthetic preview data, not live financial records.
        </p>
      </section>

      <section
        aria-label="Financial overview"
        className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        {dashboardMetrics.map((metric) => (
          <MetricCard key={metric.label} {...metric} />
        ))}
      </section>

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(340px,0.9fr)]">
        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent reconciliation</CardTitle>
              <CardDescription className="mt-1">
                Latest statement matching activity
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/reconciliation"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {reconciliationActivity.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-left text-sm">
                  <thead>
                    <tr className="text-xs text-muted-foreground">
                      <th className="px-5 py-3 font-medium">Statement</th>
                      <th className="px-4 py-3 font-medium">Transactions</th>
                      <th className="px-4 py-3 font-medium">Matched</th>
                      <th className="px-5 py-3 text-right font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reconciliationActivity.map((activity) => (
                      <tr
                        className="border-t border-border/60"
                        key={activity.name}
                      >
                        <th className="px-5 py-4 font-medium" scope="row">
                          <span className="block text-sm text-foreground">
                            {activity.name}
                          </span>
                          <span className="mt-1 block text-xs font-normal text-muted-foreground">
                            {activity.date}
                          </span>
                        </th>
                        <td className="px-4 py-4 text-muted-foreground">
                          {activity.transactions}
                        </td>
                        <td className="px-4 py-4 text-muted-foreground">
                          {activity.matched}{" "}
                          <span className="text-xs">
                            ({Math.round(
                              (activity.matched / activity.transactions) * 100,
                            )}
                            %)
                          </span>
                        </td>
                        <td className="px-5 py-4 text-right">
                          <StatusBadge status={activity.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="p-5">
                <EmptyState
                  description="Import a statement to see matching activity here."
                  icon={FileUp}
                  title="No reconciliation activity"
                />
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent findings</CardTitle>
              <CardDescription className="mt-1">
                Potential discrepancies for review
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/anomalies"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {recentFindings.length ? (
              <ul className="divide-y divide-border/60">
                {recentFindings.map((finding) => (
                  <li
                    className="flex items-start justify-between gap-3 px-5 py-4"
                    key={finding.title}
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">
                        {finding.title}
                      </p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {finding.vendor} · {finding.date}
                      </p>
                    </div>
                    <StatusBadge
                      className="mt-0.5 shrink-0 capitalize"
                      status={finding.severity}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-5">
                <EmptyState
                  description="Potential discrepancies will appear here after analysis."
                  icon={ShieldAlert}
                  title="No findings to review"
                />
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <section className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.8fr)]">
        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="flex flex-row items-start justify-between gap-4 border-b border-border/70 px-5 py-4">
            <div>
              <CardTitle className="text-[15px]">Recent investigations</CardTitle>
              <CardDescription className="mt-1">
                Evidence-backed reviews in progress
              </CardDescription>
            </div>
            <Link
              className={buttonVariants({ size: "sm", variant: "ghost" })}
              href="/investigations"
            >
              View all <ArrowRight aria-hidden="true" />
            </Link>
          </CardHeader>
          <CardContent className="p-0">
            {recentInvestigations.length ? (
              <ul className="divide-y divide-border/60">
                {recentInvestigations.map((investigation) => (
                  <li
                    className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
                    key={investigation.title}
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                        <SearchCheck aria-hidden="true" className="size-[18px]" />
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">
                          {investigation.title}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {investigation.findings} findings ·{" "}
                          {investigation.updated}
                        </p>
                      </div>
                    </div>
                    <StatusBadge
                      className="w-fit"
                      status={investigation.status}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-5">
                <EmptyState
                  description="Start an investigation to review findings with their supporting evidence."
                  icon={SearchCheck}
                  title="No investigations yet"
                />
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl border-border/80 py-0 shadow-xs">
          <CardHeader className="px-5 pt-5 pb-2">
            <CardTitle className="text-[15px]">Quick actions</CardTitle>
            <CardDescription className="mt-1">
              Pick up where your review starts
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-5 pt-3">
            <Link
              className={buttonVariants({
                className: "h-auto w-full justify-between px-3.5 py-3",
                variant: "outline",
              })}
              href="/documents"
            >
              <span className="flex items-center gap-3">
                <span className="flex size-8 items-center justify-center rounded-md bg-emerald-50 text-primary">
                  <FileUp aria-hidden="true" className="size-4" />
                </span>
                <span className="text-left">
                  <span className="block text-sm font-medium text-foreground">
                    Upload documents
                  </span>
                  <span className="mt-0.5 block text-xs font-normal text-muted-foreground">
                    Invoices and bank statements
                  </span>
                </span>
              </span>
              <ArrowUpRight
                aria-hidden="true"
                className="size-4 text-muted-foreground"
              />
            </Link>
            <Link
              className={buttonVariants({
                className: "h-auto w-full justify-between px-3.5 py-3",
                variant: "outline",
              })}
              href="/investigations"
            >
              <span className="flex items-center gap-3">
                <span className="flex size-8 items-center justify-center rounded-md bg-sky-50 text-sky-700">
                  <SearchCheck aria-hidden="true" className="size-4" />
                </span>
                <span className="text-left">
                  <span className="block text-sm font-medium text-foreground">
                    Start an investigation
                  </span>
                  <span className="mt-0.5 block text-xs font-normal text-muted-foreground">
                    Review a finding with evidence
                  </span>
                </span>
              </span>
              <ArrowUpRight
                aria-hidden="true"
                className="size-4 text-muted-foreground"
              />
            </Link>
          </CardContent>
        </Card>
      </section>

      <p className="mt-6 text-center text-xs text-muted-foreground">
        Preview data is synthetic and for demonstration only. Findings require
        human review.
      </p>
    </DashboardShell>
  );
}
