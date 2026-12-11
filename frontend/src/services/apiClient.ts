import type {
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalDetailResponse,
  AuthSessionResponse,
  DashboardSummaryResponse,
  ErrorEnvelope,
  HealthResponse,
  IntegrationsStatusResponse,
  OAuthStartResponse,
  OwnerLoginRequest,
  PaginatedApprovalsResponse,
  PaginatedAuditLogsResponse,
  PaginatedRunsResponse,
  ResetHistoryResponse,
  ToolsListResponse,
  UserRole,
  WorkflowRunResponse
} from "../types/api";

export const DEFAULT_API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

function resolveBaseUrl(raw: string): string {
  const trimmed = raw.replace(/\/$/, "");
  if (
    trimmed.startsWith("/") &&
    typeof window !== "undefined" &&
    window.location?.origin &&
    window.location.origin !== "null"
  ) {
    return `${window.location.origin}${trimmed}`;
  }
  return trimmed;
}

export interface AuthHeadersContext {
  userId: string;
  userRole: UserRole;
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details?: Record<string, unknown>;
  public readonly requestId?: string | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    requestId?: string | null;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details;
    this.requestId = params.requestId;
  }
}

export interface ListRunsParams {
  status?: string;
  limit?: number;
  offset?: number;
}

export interface ListApprovalsParams {
  status?: string;
  run_id?: string;
  limit?: number;
  offset?: number;
}

export interface ListAuditLogsParams {
  run_id?: string;
  event_type?: string;
  decision?: string;
  tool_name?: string;
  limit?: number;
  offset?: number;
}

function buildQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const serialized = search.toString();
  return serialized ? `?${serialized}` : "";
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private authProvider: () => AuthHeadersContext | null;
  private csrfToken: string | null = null;

  constructor(options?: {
    baseUrl?: string;
    timeoutMs?: number;
    authProvider?: () => AuthHeadersContext | null;
  }) {
    this.baseUrl = resolveBaseUrl(options?.baseUrl ?? DEFAULT_API_BASE_URL);
    this.timeoutMs = options?.timeoutMs ?? 15000;
    this.authProvider = options?.authProvider ?? (() => null);
  }

  public setAuthProvider(provider: () => AuthHeadersContext | null): void {
    this.authProvider = provider;
  }

  public setCsrfToken(token: string | null): void {
    this.csrfToken = token;
  }

  public getBaseUrl(): string {
    return this.baseUrl;
  }

  public getAuthHeaders(): Record<string, string> {
    const auth = this.authProvider();
    if (!auth) {
      return {};
    }
    return {
      "X-User-Id": auth.userId,
      "X-User-Role": auth.userRole
    };
  }

  private async request<T>(
    path: string,
    init: RequestInit & { retrySafeGet?: boolean; timeoutMs?: number } = {}
  ): Promise<T> {
    const method = (init.method ?? "GET").toUpperCase();
    const isSafeGet = method === "GET" && init.retrySafeGet !== false;
    const maxAttempts = isSafeGet ? 3 : 1;
    const timeoutMs = init.timeoutMs ?? this.timeoutMs;

    let lastError: unknown;

    for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
      const isJsdom =
        typeof navigator !== "undefined" &&
        navigator.userAgent.toLowerCase().includes("jsdom");
      const controller = !isJsdom && typeof AbortController !== "undefined" ? new AbortController() : null;
      let timeoutHandle: ReturnType<typeof setTimeout> | undefined;

      const timeoutPromise = new Promise<never>((_, reject) => {
        timeoutHandle = setTimeout(() => {
          controller?.abort();
          reject(
            new ApiError({
              status: 408,
              code: "REQUEST_TIMEOUT",
              message: `Request to ${path} timed out after ${timeoutMs}ms.`
            })
          );
        }, timeoutMs);
      });

      try {
        const isMutating = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
        const fetchPromise = fetch(`${this.baseUrl}${path}`, {
          ...init,
          method,
          credentials: "include",
          ...(init.signal
            ? { signal: init.signal }
            : controller
              ? { signal: controller.signal }
              : {}),
          headers: {
            Accept: "application/json",
            ...(init.body ? { "Content-Type": "application/json" } : {}),
            ...(isMutating && this.csrfToken ? { "X-CSRF-Token": this.csrfToken } : {}),
            ...this.getAuthHeaders(),
            ...(init.headers as Record<string, string> | undefined)
          }
        });

        const response = await Promise.race([fetchPromise, timeoutPromise]);

        if (!response.ok) {
          const parsedError = await this.parseErrorResponse(response);
          // Retry only on transient 5xx responses for safe GETs
          if (isSafeGet && response.status >= 500 && attempt < maxAttempts) {
            await sleep(250 * attempt);
            continue;
          }
          throw parsedError;
        }

        return (await response.json()) as T;
      } catch (err) {
        if (err instanceof ApiError) {
          throw err;
        }
        lastError = err;
        const isAbort = err instanceof DOMException && err.name === "AbortError";
        if (isAbort) {
          throw new ApiError({
            status: 408,
            code: "REQUEST_TIMEOUT",
            message: `Request to ${path} timed out after ${timeoutMs}ms.`
          });
        }
        if (isSafeGet && attempt < maxAttempts) {
          await sleep(250 * attempt);
          continue;
        }
        throw new ApiError({
          status: 0,
          code: "NETWORK_ERROR",
          message:
            err instanceof Error
              ? err.message
              : "Unable to reach the WorkPilot AI backend."
        });
      } finally {
        clearTimeout(timeoutHandle);
      }
    }

    throw lastError;
  }

  private async parseErrorResponse(response: Response): Promise<ApiError> {
    let rawBody: unknown = null;
    try {
      rawBody = await response.json();
    } catch {
      rawBody = null;
    }

    if (
      rawBody &&
      typeof rawBody === "object" &&
      "error" in rawBody &&
      rawBody.error &&
      typeof rawBody.error === "object"
    ) {
      const envelope = rawBody as ErrorEnvelope;
      return new ApiError({
        status: response.status,
        code: envelope.error.code || `HTTP_${response.status}`,
        message: envelope.error.message || response.statusText,
        details: envelope.error.details,
        requestId: envelope.error.request_id
      });
    }

    const detail =
      rawBody && typeof rawBody === "object" && "detail" in rawBody
        ? String((rawBody as { detail: unknown }).detail)
        : response.statusText || `HTTP error ${response.status}`;

    return new ApiError({
      status: response.status,
      code: `HTTP_${response.status}`,
      message: detail
    });
  }

  public getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/health", { retrySafeGet: false });
  }

  public getAuthSession(): Promise<AuthSessionResponse> {
    return this.request<AuthSessionResponse>("/auth/session", { retrySafeGet: false });
  }

  public ownerLogin(payload: OwnerLoginRequest): Promise<AuthSessionResponse> {
    return this.request<AuthSessionResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload)
    });
  }

  public logout(): Promise<{ status: string }> {
    return this.request<{ status: string }>("/auth/logout", { method: "POST" });
  }

  public startGoogleAuthLogin(): Promise<OAuthStartResponse> {
    return this.request<OAuthStartResponse>("/auth/google/start", { retrySafeGet: false });
  }

  public startGoogleConnect(): Promise<OAuthStartResponse> {
    return this.request<OAuthStartResponse>("/integrations/google/start", { retrySafeGet: false });
  }

  public disconnectGoogle(): Promise<{ status: string }> {
    return this.request<{ status: string }>("/integrations/google/disconnect", {
      method: "POST"
    });
  }

  public getDashboardSummary(): Promise<DashboardSummaryResponse> {
    return this.request<DashboardSummaryResponse>("/dashboard/summary");
  }

  public createRun(prompt: string): Promise<WorkflowRunResponse> {
    return this.request<WorkflowRunResponse>("/runs", {
      method: "POST",
      body: JSON.stringify({ prompt }),
      timeoutMs: 30000
    });
  }

  public listRuns(params: ListRunsParams = {}): Promise<PaginatedRunsResponse> {
    const query = buildQuery({
      status: params.status,
      limit: params.limit,
      offset: params.offset
    });
    return this.request<PaginatedRunsResponse>(`/runs${query}`);
  }

  public getRun(runId: string): Promise<WorkflowRunResponse> {
    return this.request<WorkflowRunResponse>(`/runs/${encodeURIComponent(runId)}`);
  }

  public cancelRun(runId: string): Promise<WorkflowRunResponse> {
    return this.request<WorkflowRunResponse>(
      `/runs/${encodeURIComponent(runId)}/cancel`,
      { method: "POST" }
    );
  }

  public resetCompletedHistory(): Promise<ResetHistoryResponse> {
    return this.request<ResetHistoryResponse>("/runs/completed", {
      method: "DELETE"
    });
  }

  public listApprovals(
    params: ListApprovalsParams = {}
  ): Promise<PaginatedApprovalsResponse> {
    const query = buildQuery({
      status: params.status,
      run_id: params.run_id,
      limit: params.limit,
      offset: params.offset
    });
    return this.request<PaginatedApprovalsResponse>(`/approvals${query}`);
  }

  public getApproval(approvalId: string): Promise<ApprovalDetailResponse> {
    return this.request<ApprovalDetailResponse>(
      `/approvals/${encodeURIComponent(approvalId)}`
    );
  }

  public decideApproval(
    approvalId: string,
    payload: ApprovalDecisionRequest
  ): Promise<ApprovalDecisionResponse> {
    return this.request<ApprovalDecisionResponse>(
      `/approvals/${encodeURIComponent(approvalId)}/decision`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        timeoutMs: 30000
      }
    );
  }

  public listTools(): Promise<ToolsListResponse> {
    return this.request<ToolsListResponse>("/tools");
  }

  public listAuditLogs(
    params: ListAuditLogsParams = {}
  ): Promise<PaginatedAuditLogsResponse> {
    const query = buildQuery({
      run_id: params.run_id,
      event_type: params.event_type,
      decision: params.decision,
      tool_name: params.tool_name,
      limit: params.limit,
      offset: params.offset
    });
    return this.request<PaginatedAuditLogsResponse>(`/audit-logs${query}`);
  }

  public getIntegrationsStatus(): Promise<IntegrationsStatusResponse> {
    return this.request<IntegrationsStatusResponse>("/integrations/status");
  }
}

export const apiClient = new ApiClient();
