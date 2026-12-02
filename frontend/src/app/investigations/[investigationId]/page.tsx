"use client";

import { useParams } from "next/navigation";
import { InvestigationDetail } from "@/components/investigations/investigation-detail";

export default function InvestigationDetailPage() {
  const { investigationId } = useParams<{ investigationId: string }>();
  return <InvestigationDetail investigationId={investigationId} />;
}
