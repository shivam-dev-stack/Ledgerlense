import Link from "next/link";
import { ArrowLeft, Construction } from "lucide-react";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { PageHeading } from "@/components/dashboard/page-heading";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

type ComingSoonPageProps = {
  title: string;
  description: string;
};

export function ComingSoonPage({
  title,
  description,
}: ComingSoonPageProps) {
  return (
    <DashboardShell>
      <PageHeading description={description} title={title} />
      <Card className="rounded-xl border-border/80 shadow-xs">
        <CardContent className="flex min-h-72 flex-col items-center justify-center px-6 py-10 text-center">
          <span className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
            <Construction aria-hidden="true" className="size-5" />
          </span>
          <h2 className="mt-4 text-base font-semibold">
            This section is not available in the preview
          </h2>
          <p className="mt-2 max-w-md text-sm leading-relaxed text-muted-foreground">
            This workflow is planned for a later phase. Document upload and
            listing are available in the Documents section.
          </p>
          <Link
            className={buttonVariants({
              className: "mt-5",
              variant: "outline",
            })}
            href="/dashboard"
          >
            <ArrowLeft aria-hidden="true" />
            Back to overview
          </Link>
        </CardContent>
      </Card>
    </DashboardShell>
  );
}
