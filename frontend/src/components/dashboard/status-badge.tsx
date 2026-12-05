import { Badge } from "@/components/ui/badge";

type StatusBadgeProps = {
  status: string;
  className?: string;
};

const statusStyles: Record<string, string> = {
  "Needs review": "border-amber-200 bg-amber-50 text-amber-800",
  "Requires review": "border-amber-200 bg-amber-50 text-amber-800",
  "Requires Review": "border-amber-200 bg-amber-50 text-amber-800",
  Open: "border-rose-200 bg-rose-50 text-rose-700",
  critical: "border-rose-300 bg-rose-100 text-rose-800",
  high: "border-rose-200 bg-rose-50 text-rose-700",
  Completed: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Text extracted": "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Partially extracted": "border-amber-200 bg-amber-50 text-amber-800",
  "Awaiting AI": "border-amber-200 bg-amber-50 text-amber-800",
  "OCR required": "border-amber-200 bg-amber-50 text-amber-800",
  "Extraction failed": "border-rose-200 bg-rose-50 text-rose-700",
  Normalized: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Already normalized": "border-sky-200 bg-sky-50 text-sky-800",
  Skipped: "border-amber-200 bg-amber-50 text-amber-800",
  Debit: "border-amber-200 bg-amber-50 text-amber-800",
  Credit: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Completed with evidence": "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Completed with insufficient evidence":
    "border-amber-200 bg-amber-50 text-amber-800",
  "Completed (legacy status)": "border-slate-200 bg-slate-100 text-slate-700",
  "Partially investigated": "border-amber-200 bg-amber-50 text-amber-800",
  Allocated: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Paid: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Fully allocated": "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Fully Allocated": "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Partially allocated": "border-sky-200 bg-sky-50 text-sky-800",
  "Partially Allocated": "border-sky-200 bg-sky-50 text-sky-800",
  "Partially paid": "border-sky-200 bg-sky-50 text-sky-800",
  "Partially Paid": "border-sky-200 bg-sky-50 text-sky-800",
  "Left unmatched": "border-amber-200 bg-amber-50 text-amber-800",
  "Left Unmatched": "border-amber-200 bg-amber-50 text-amber-800",
  Unallocated: "border-amber-200 bg-amber-50 text-amber-800",
  Rejected: "border-slate-200 bg-slate-100 text-slate-700",
  "In progress": "border-sky-200 bg-sky-50 text-sky-800",
  "Under review": "border-sky-200 bg-sky-50 text-sky-800",
  "Under Review": "border-sky-200 bg-sky-50 text-sky-800",
  Confirmed: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Dismissed: "border-slate-200 bg-slate-100 text-slate-700",
  Resolved: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Uploaded: "border-slate-200 bg-slate-100 text-slate-700",
  Queued: "border-sky-200 bg-sky-50 text-sky-800",
  Processing: "border-sky-200 bg-sky-50 text-sky-800",
  Failed: "border-rose-200 bg-rose-50 text-rose-700",
  Running: "border-sky-200 bg-sky-50 text-sky-800",
  medium: "border-amber-200 bg-amber-50 text-amber-800",
  low: "border-slate-200 bg-slate-100 text-slate-700",
  Connected: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Configured: "border-emerald-200 bg-emerald-50 text-emerald-800",
  Available: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "Not configured": "border-amber-200 bg-amber-50 text-amber-800",
  Unavailable: "border-rose-200 bg-rose-50 text-rose-700",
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
