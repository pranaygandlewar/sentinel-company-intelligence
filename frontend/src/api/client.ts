import {
  AIHealthResponse,
  ApiErrorEnvelope,
  CreateInvestigationPayload,
  HealthResponse,
  InvestigationDetail,
  InvestigationEventsResponse,
  InvestigationEvidenceResponse,
  InvestigationExecuteResponse,
  InvestigationListResponse,
  InvestigationReportResponse,
} from "../types/investigation";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "") || "http://127.0.0.1:8000";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(message: string, status = 0, code = "REQUEST_FAILED") {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
  }
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  let message = `Request failed with status ${response.status}`;
  let code = `HTTP_${response.status}`;
  try {
    const data = (await response.json()) as ApiErrorEnvelope;
    if (data?.error?.message) {
      message = data.error.message;
      if (data.error.details && data.error.details.length > 0) {
        const detailMsg = data.error.details
          .map((d) => (d.field ? `${d.field}: ${d.message}` : d.message))
          .filter(Boolean)
          .join("; ");
        if (detailMsg) {
          message = detailMsg;
        }
      }
    }
    if (data?.error?.code) {
      code = data.error.code;
    }
  } catch {
    // Ignore non-JSON error payloads
  }
  return new ApiClientError(message, response.status, code);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      ...init,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(
      `Unable to reach SENTINEL API at ${API_BASE_URL}. Ensure the FastAPI server is running.`,
      0,
      "NETWORK_ERROR"
    );
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>("/health", { signal });
}

export function getAiHealth(signal?: AbortSignal): Promise<AIHealthResponse> {
  return request<AIHealthResponse>("/api/ai/health", { signal });
}

export function listInvestigations(signal?: AbortSignal): Promise<InvestigationListResponse> {
  return request<InvestigationListResponse>("/api/investigations", { signal });
}

export function createInvestigation(
  payload: CreateInvestigationPayload
): Promise<InvestigationDetail> {
  return request<InvestigationDetail>("/api/investigations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getInvestigation(
  investigationId: string,
  signal?: AbortSignal
): Promise<InvestigationDetail> {
  return request<InvestigationDetail>(
    `/api/investigations/${encodeURIComponent(investigationId)}`,
    { signal }
  );
}

export function deleteInvestigation(investigationId: string): Promise<void> {
  return request<void>(
    `/api/investigations/${encodeURIComponent(investigationId)}`,
    { method: "DELETE" }
  );
}

export function executeInvestigation(
  investigationId: string
): Promise<InvestigationExecuteResponse> {
  return request<InvestigationExecuteResponse>(
    `/api/investigations/${encodeURIComponent(investigationId)}/execute`,
    { method: "POST" }
  );
}

export function getInvestigationEvents(
  investigationId: string,
  signal?: AbortSignal
): Promise<InvestigationEventsResponse> {
  return request<InvestigationEventsResponse>(
    `/api/investigations/${encodeURIComponent(investigationId)}/events`,
    { signal }
  );
}

export function getInvestigationEvidence(
  investigationId: string,
  signal?: AbortSignal
): Promise<InvestigationEvidenceResponse> {
  return request<InvestigationEvidenceResponse>(
    `/api/investigations/${encodeURIComponent(investigationId)}/evidence`,
    { signal }
  );
}

export function getInvestigationReport(
  investigationId: string,
  signal?: AbortSignal
): Promise<InvestigationReportResponse> {
  return request<InvestigationReportResponse>(
    `/api/investigations/${encodeURIComponent(investigationId)}/report`,
    { signal }
  );
}

export async function exportInvestigationReportMarkdown(
  investigationId: string
): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE_URL}/api/investigations/${encodeURIComponent(investigationId)}/report/export`
    );
  } catch {
    throw new ApiClientError(
      `Unable to reach SENTINEL API at ${API_BASE_URL}. Ensure the FastAPI server is running.`,
      0,
      "NETWORK_ERROR"
    );
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return response.blob();
}
