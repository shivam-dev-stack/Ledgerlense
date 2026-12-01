import { Badge } from "@/components/ui/badge";

type StatusBadgeProps = {
  status: string;
  className?: string;
};

const statusStyles: Record<string, string> = {
  "Needs review": "border-amber-200 bg-amber-50 text-amber-800",
  Open: "border-rose-200 bg-rose-50 text-rose-700",
  Completed: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "In progress": "border-sky-200 bg-sky-50 text-sky-800",
  high: "border-rose-200 bg-rose-50 text-rose-700",
  medium: "border-amber-200 bg-amber-50 text-amber-800",
  low: "border-slate-200 bg-slate-100 text-slate-700",
};

export function StatusBadge({ status, className }: StatusBadgeProps) {
  return (
    <Badge
      variant="outline"
      className={`${statusStyles[status] ?? "border-border bg-muted text-muted-foreground"} ${className ?? ""}`}
    >
      {status}
    </Badge>
  );
}
