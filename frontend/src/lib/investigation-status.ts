export interface InvestigationStatusPresentation {
  label: string;
  description: string;
}

export type InvestigationStatus =
  | "running"
  | "completed_with_evidence"
  | "completed_insufficient_evidence"
  | "partially_investigated"
  | "failed"
  | "completed";

const STATUS_PRESENTATION: Record<
  InvestigationStatus,
  InvestigationStatusPresentation
> = {
  running: {
    label: "Running",
    description:
      "The backend is still processing the investigation. No conclusion is available yet.",
  },
  completed_with_evidence: {
    label: "Completed with evidence",
    description:
      "The workflow completed and retrieved evidence. This does not verify a financial discrepancy or establish fraud.",
  },
  completed_insufficient_evidence: {
    label: "Completed with insufficient evidence",
    description:
      "The workflow completed, but retrieved evidence was insufficient to establish a financial conclusion.",
  },
  partially_investigated: {
    label: "Partially investigated",
    description:
      "Some investigation steps ran, but the workflow did not complete. Do not treat this as a financial conclusion.",
  },
  failed: {
    label: "Failed",
    description:
      "The workflow failed before meaningful investigation work was completed.",
  },
  completed: {
    label: "Completed (legacy status)",
    description:
      "This historical status predates evidence outcome tracking; the investigation result is not classified.",
  },
};

export function getInvestigationStatusPresentation(
  status: string,
): InvestigationStatusPresentation {
  if (status in STATUS_PRESENTATION) {
    return STATUS_PRESENTATION[status as InvestigationStatus];
  }

  return {
    label: "Unknown status",
    description:
      "The backend returned an unrecognized investigation status. Do not infer a result.",
  };
}

export function canGenerateInvestigationReport(status: string): boolean {
  return [
    "completed",
    "completed_with_evidence",
    "completed_insufficient_evidence",
  ].includes(status);
}