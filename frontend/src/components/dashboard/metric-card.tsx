import {
  AlertTriangle,
  ChartNoAxesCombined,
  Landmark,
  ReceiptText,
  type LucideIcon,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";

const icons: Record<string, LucideIcon> = {
  receipt: ReceiptText,
  landmark: Landmark,
  chart: ChartNoAxesCombined,
  alert: AlertTriangle,
};

const tones: Record<string, string> = {
  green: "bg-emerald-50 text-emerald-700",
  slate: "bg-slate-100 text-slate-700",
  blue: "bg-sky-50 text-sky-700",
  amber: "bg-amber-50 text-amber-700",
};

type MetricCardProps = {
  label: string;
  value: string;
  detail: string;
  icon: "receipt" | "landmark" | "chart" | "alert";
  tone: "green" | "slate" | "blue" | "amber";
  progress?: number;
};

export function MetricCard({
  label,
  value,
  detail,
  icon,
  tone,
  progress,
}: MetricCardProps) {
  const Icon = icons[icon] ?? ReceiptText;

  return (
    <Card className="gap-0 rounded-xl border-border/80 py-0 shadow-xs">
      <CardContent className="p-5">
        <div className="flex items-start justify-between">
          <p className="text-sm font-medium text-muted-foreground">{label}</p>
          <span
            className={`flex size-9 items-center justify-center rounded-lg ${tones[tone] ?? tones.slate}`}
          >
            <Icon aria-hidden="true" className="size-[18px]" />
          </span>
        </div>
        <div className="mt-4 flex items-baseline gap-2">
          <p className="text-[1.8rem] leading-none font-semibold tracking-tight">
            {value}
          </p>
        </div>
        <p className="mt-2 text-xs text-muted-foreground">{detail}</p>
        {progress !== undefined ? (
          <div
            aria-label={`Reconciliation progress ${progress}%`}
            aria-valuemax={100}
            aria-valuemin={0}
            aria-valuenow={progress}
            className="mt-4 h-1.5 overflow-hidden rounded-full bg-muted"
            role="progressbar"
          >
            <div
              className="h-full rounded-full bg-primary"
              style={{ width: `${progress}%` }}
            />
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
