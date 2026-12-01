export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Vendor {
  id: string;
  display_name: string;
  normalized_name: string;
}

export interface Invoice {
  id: string;
  vendor: Vendor;
  invoice_number: string;
  invoice_date: string;
  due_date: string | null;
  currency: string;
  total_amount: string;
  source_document_id: string;
  extraction_id: string;
}

export interface BankTransaction {
  id: string;
  transaction_date: string;
  description: string | null;
  reference_number: string | null;
  direction: "debit" | "credit";
  amount: string;
  currency: string;
  source_document_id: string;
  extraction_id: string;
  source_row_number: number;
}

export interface ReconciliationRun {
  id: string;
  status: "running" | "completed" | "failed";
  started_at: string;
  completed_at: string | null;
  algorithm_version: string;
  summary: Record<string, unknown>;
  error_details: Record<string, unknown> | null;
}

export interface Finding {
  id: string;
  finding_type: string;
  severity: "low" | "medium" | "high" | "critical";
  status: "open" | "under_review" | "confirmed" | "dismissed" | "resolved";
  title: string;
  description: string;
  vendor_id: string | null;
  invoice_id: string | null;
  bank_transaction_id: string | null;
  created_at: string;
}

export interface Investigation {
  id: string;
  user_question: string;
  status: "running" | "completed" | "failed";
  related_finding_ids: string[];
  started_at: string;
  completed_at: string | null;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getApiBaseUrl(): string {
  const configuredUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (!configuredUrl) {
    throw new Error(
      "NEXT_PUBLIC_API_BASE_URL is not configured. Set it in the frontend environment.",
    );
  }

  const baseUrl = configuredUrl.replace(/\/+$/, "");
  return baseUrl.endsWith("/api/v1") ? baseUrl : `${baseUrl}/api/v1`;
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const normalizedPath = path.replace(/^\/+/, "");
  const headers = new Headers(init?.headers);
  headers.set("Accept", "application/json");
  const response = await fetch(`${getApiBaseUrl()}/${normalizedPath}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    let message = `API request failed with status ${response.status}`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        message = body.detail;
      }
    } catch {
      // Keep the HTTP status message when an error response is not JSON.
    }
    throw new ApiError(message, response.status);
  }

  return (await response.json()) as T;
}

export const apiClient = {
  get: <T>(path: string, init?: Omit<RequestInit, "method">) =>
    request<T>(path, { ...init, method: "GET" }),
  post: <T>(
    path: string,
    body: unknown,
    init?: Omit<RequestInit, "method" | "body">,
  ) => {
    const headers = new Headers(init?.headers);
    headers.set("Content-Type", "application/json");
    return request<T>(path, {
      ...init,
      method: "POST",
      headers,
      body: JSON.stringify(body),
    });
  },
};
