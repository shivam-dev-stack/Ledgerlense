"use client";

import { useParams } from "next/navigation";
import { DocumentExtractionDetail } from "@/components/documents/document-extraction-detail";

export default function DocumentDetailPage() {
  const { documentId } = useParams<{ documentId: string }>();
  return <DocumentExtractionDetail documentId={documentId} />;
}
