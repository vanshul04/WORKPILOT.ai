export type RiskLevel = "READ" | "DRAFT" | "WRITE_SENSITIVE";

export type RunStatus =
  | "PENDING"
  | "RUNNING"
  | "WAITING_APPROVAL"
  | "COMPLETED"
  | "REJECTED"
  | "FAILED"
  | "CANCELLED";

export type ApprovalStatus =
  | "PENDING"
  | "APPROVED"
  | "REJECTED"
  | "EXPIRED"
  | "CONSUMED";

export type ApprovalDecision = "APPROVE" | "REJECT";

export type UserRole = "viewer" | "operator" | "approver" | "admin";

export type PolicyDecision = "ALLOW" | "DENY" | "REQUIRE_APPROVAL" | "ERROR";

export interface ErrorDetail {
  code: string;
  message: string;
  details?: Record<string, unknown>;
  request_id?: string | null;
}

export interface ErrorEnvelope {
  error: ErrorDetail;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  environment: string;
  database: string;
  ai_provider: string;
  integrations_provider: string;
  timestamp: string;
}

export interface CreateRunRequest {
  prompt: string;
}

export interface WorkflowStepSchema {
  id: string;
  step_index: number;
  step_type: string;
  tool_name: string | null;
  risk_level: RiskLevel | string | null;
  status: string;
  tool_args: Record<string, unknown> | null;
  sanitized_output: Record<string, unknown> | null;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface ApprovalSummarySchema {
  id: string;
  tool_name: string;
  risk_level: RiskLevel | string;
  status: ApprovalStatus | string;
  proposed_args: Record<string, unknown>;
  args_hash: string;
  rationale: string | null;
  expires_at: string;
}

export interface WorkflowRunResponse {
  id: string;
  user_id: string;
  status: RunStatus | string;
  user_prompt: string;
  ai_provider: string;
  integration_provider: string;
  final_summary: string | null;
  error_message: string | null;
  steps: WorkflowStepSchema[];
  pending_approvals: ApprovalSummarySchema[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface PaginatedRunsResponse {
  items: WorkflowRunResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ResetHistoryResponse {
  deleted_count: number;
  message: string;
}

export interface ApprovalDetailResponse {
  id: string;
  run_id: string;
  step_id: string;
  requested_by_user_id: string;
  reviewed_by_user_id: string | null;
  tool_name: string;
  risk_level: RiskLevel | string;
  status: ApprovalStatus | string;
  proposed_args: Record<string, unknown>;
  args_hash: string;
  rationale: string | null;
  decision_note: string | null;
  expires_at: string;
  decided_at: string | null;
  consumed_at: string | null;
  created_at: string;
}

export interface PaginatedApprovalsResponse {
  items: ApprovalDetailResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApprovalDecisionRequest {
  decision: ApprovalDecision;
  note?: string | null;
}

export interface ApprovalOutcomeSchema {
  id: string;
  status: ApprovalStatus | string;
  decided_at: string | null;
  consumed_at: string | null;
}

export interface ExecutedStepOutcomeSchema {
  tool_name: string | null;
  status: string;
  sanitized_output: Record<string, unknown> | null;
  error_message: string | null;
}

export interface ApprovalDecisionResponse {
  approval: ApprovalOutcomeSchema;
  run_status: RunStatus | string;
  final_summary: string | null;
  executed_step: ExecutedStepOutcomeSchema | null;
  pending_approvals: ApprovalSummarySchema[];
}

export interface ToolMetadata {
  name: string;
  provider: string;
  description: string;
  risk_level: RiskLevel | string;
  requires_approval: boolean;
  allowed_roles: UserRole[];
  input_schema: Record<string, unknown>;
}

export interface ToolsListResponse {
  items: ToolMetadata[];
}

export interface AuditLogEntry {
  id: string;
  run_id: string | null;
  step_id: string | null;
  approval_id: string | null;
  actor_user_id: string | null;
  actor_role: UserRole | string;
  event_type: string;
  tool_name: string | null;
  risk_level: RiskLevel | string | null;
  decision: PolicyDecision | string;
  sanitized_input: Record<string, unknown> | null;
  sanitized_output: Record<string, unknown> | null;
  duration_ms: number | null;
  error_code: string | null;
  created_at: string;
}

export interface PaginatedAuditLogsResponse {
  items: AuditLogEntry[];
  total: number;
  limit: number;
  offset: number;
}

export interface ProviderConnectionStatus {
  mode: string;
  status: string;
  credentials_required: boolean;
  granted_scopes?: string[];
  account_email?: string | null;
  message?: string;
}

export interface IntegrationsStatusResponse {
  ai_provider: string;
  configured_ai_provider: string;
  gemini_configured?: boolean;
  gemini_model?: string;
  last_gemini_inference_at?: string | null;
  integrations_provider: string;
  oauth_configured?: boolean;
  token_encryption_configured?: boolean;
  account_email?: string | null;
  granted_scopes?: string[];
  token_expires_at?: string | null;
  auth_mode: string;
  environment?: string;
  providers: Record<string, ProviderConnectionStatus>;
}

export interface AuthUserSchema {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  auth_mode: string;
}

export interface AuthSessionResponse {
  authenticated: boolean;
  environment: string;
  local_dev_auth_enabled: boolean;
  google_oauth_configured: boolean;
  password_login_configured: boolean;
  csrf_token: string | null;
  user: AuthUserSchema | null;
}

export interface OwnerLoginRequest {
  email: string;
  password: string;
}

export interface OAuthStartResponse {
  authorization_url: string;
  state: string;
}

export interface DashboardTrendPoint {
  label: string;
  total: number;
  completed: number;
  failed: number;
}

export interface DashboardCountItem {
  label: string;
  count: number;
}

export interface DashboardSummaryResponse {
  total_runs: number;
  completed_runs: number;
  waiting_approval_runs: number;
  failed_or_cancelled_runs: number;
  pending_approvals: number;
  registered_tools: number;
  trend: DashboardTrendPoint[];
  approval_distribution: DashboardCountItem[];
  tool_distribution: DashboardCountItem[];
}

export type WorkflowSSEEventType =
  | "workflow.started"
  | "plan.created"
  | "tool.started"
  | "tool.completed"
  | "approval.required"
  | "approval.decided"
  | "workflow.completed"
  | "workflow.failed";

export interface WorkflowSSEEvent {
  event: WorkflowSSEEventType | string;
  run_id: string;
  timestamp: string;
  data: Record<string, unknown>;
}
