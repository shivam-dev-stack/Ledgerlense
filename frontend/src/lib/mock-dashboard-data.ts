// Demo-only fixture. Keep it out of the live dashboard runtime.
export type MockSeverity = "high" | "medium" | "low";
export type MockStatus =
  | "Needs review"
  | "Completed"
  | "In progress"
  | "Open";

export const dashboardMetrics = [
  {
    label: "Total invoices",
    value: "248",
    detail: "Across 32 vendors",
    icon: "receipt",
    tone: "green",
  },
  {
    label: "Bank transactions",
    value: "1,284",
    detail: "Current statement period",
    icon: "landmark",
    tone: "slate",
  },
  {
    label: "Reconciliation progress",
    value: "92%",
    detail: "1,176 of 1,284 transactions",
    icon: "chart",
    tone: "blue",
    progress: 92,
  },
  {
    label: "Open findings",
    value: "7",
    detail: "3 need attention",
    icon: "alert",
    tone: "amber",
  },
] as const;

export const reconciliationActivity: {
  name: string;
  date: string;
  transactions: number;
  matched: number;
  status: MockStatus;
}[] = [
  {
    name: "April bank statement",
    date: "Today, 9:42 AM",
    transactions: 128,
    matched: 121,
    status: "Completed",
  },
  {
    name: "March bank statement",
    date: "Yesterday, 2:18 PM",
    transactions: 304,
    matched: 304,
    status: "Completed",
  },
  {
    name: "Northstar Supply invoices",
    date: "Apr 14, 11:06 AM",
    transactions: 46,
    matched: 39,
    status: "Needs review",
  },
];

export const recentFindings: {
  title: string;
  vendor: string;
  date: string;
  severity: MockSeverity;
  status: MockStatus;
}[] = [
  {
    title: "Possible duplicate payment",
    vendor: "Northstar Supply Co.",
    date: "Apr 16, 2025",
    severity: "high",
    status: "Needs review",
  },
  {
    title: "Invoice amount mismatch",
    vendor: "Brightline Office Goods",
    date: "Apr 15, 2025",
    severity: "medium",
    status: "Open",
  },
  {
    title: "Unmatched bank transaction",
    vendor: "Metro Utilities",
    date: "Apr 12, 2025",
    severity: "low",
    status: "Open",
  },
];

export const recentInvestigations: {
  title: string;
  findings: number;
  updated: string;
  status: MockStatus;
}[] = [
  {
    title: "Northstar payment review",
    findings: 2,
    updated: "Updated today",
    status: "In progress",
  },
  {
    title: "Q1 vendor discrepancies",
    findings: 4,
    updated: "Updated Apr 14",
    status: "Completed",
  },
];
