"""Pydantic v2 request and response schemas matching docs/API_DESIGN.md."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import ApprovalDecision, ApprovalStatus, RiskLevel, UserRole


class ErrorDetail(BaseModel):
    """Structured error payload inside ErrorEnvelope."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    """Standard error envelope returned across all API errors."""

    error: ErrorDetail


class CreateRunRequest(BaseModel):
    """Payload to start a new natural-language workflow run."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=3, max_length=4000)


class WorkflowStepSchema(BaseModel):
    """Serialized workflow execution step."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_index: int
    step_type: str
    tool_name: str | None = None
    risk_level: str | None = None
    status: str
    tool_args: dict[str, Any] | None = None
    sanitized_output: dict[str, Any] | None = None
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class ApprovalSummarySchema(BaseModel):
    """Compact approval representation embedded in run responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tool_name: str
    risk_level: RiskLevel | str
    status: ApprovalStatus | str
    proposed_args: dict[str, Any]
    args_hash: str
    rationale: str | None = None
    expires_at: datetime


class WorkflowRunResponse(BaseModel):
    """Full workflow run representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    status: str
    user_prompt: str
    ai_provider: str
    integration_provider: str
    final_summary: str | None = None
    error_message: str | None = None
    steps: list[WorkflowStepSchema] = Field(default_factory=list)
    pending_approvals: list[ApprovalSummarySchema] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class PaginatedRunsResponse(BaseModel):
    """Paginated list of workflow runs."""

    items: list[WorkflowRunResponse]
    total: int
    limit: int
    offset: int


class ResetHistoryResponse(BaseModel):
    """Summary returned after deleting completed workflow run history."""

    deleted_count: int
    message: str


class ApprovalDetailResponse(BaseModel):
    """Detailed approval request view for inspection before decision."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    step_id: UUID
    requested_by_user_id: UUID
    reviewed_by_user_id: UUID | None = None
    tool_name: str
    risk_level: str
    status: str
    proposed_args: dict[str, Any]
    args_hash: str
    rationale: str | None = None
    decision_note: str | None = None
    expires_at: datetime
    decided_at: datetime | None = None
    consumed_at: datetime | None = None
    created_at: datetime


class PaginatedApprovalsResponse(BaseModel):
    """Paginated list of approval requests."""

    items: list[ApprovalDetailResponse]
    total: int
    limit: int
    offset: int


class ApprovalDecisionRequest(BaseModel):
    """Request body for POST /api/v1/approvals/{approval_id}/decision."""

    model_config = ConfigDict(extra="forbid")

    decision: ApprovalDecision
    note: str | None = Field(default=None, max_length=1000)


class ApprovalOutcomeSchema(BaseModel):
    """Updated approval state returned after decision + resume."""

    id: UUID
    status: str
    decided_at: datetime | None = None
    consumed_at: datetime | None = None


class ExecutedStepOutcomeSchema(BaseModel):
    """Outcome of the step associated with the decided approval."""

    tool_name: str | None = None
    status: str
    sanitized_output: dict[str, Any] | None = None
    error_message: str | None = None


class ApprovalDecisionResponse(BaseModel):
    """Response returned by POST /api/v1/approvals/{approval_id}/decision."""

    approval: ApprovalOutcomeSchema
    run_status: str
    final_summary: str | None = None
    executed_step: ExecutedStepOutcomeSchema | None = None
    pending_approvals: list[ApprovalSummarySchema] = Field(default_factory=list)


class ToolMetadataSchema(BaseModel):
    """Registered workspace tool metadata and JSON schema."""

    name: str
    provider: str
    description: str
    risk_level: str
    requires_approval: bool
    allowed_roles: list[UserRole | str]
    input_schema: dict[str, Any]


class ToolsListResponse(BaseModel):
    """List of registered tools."""

    items: list[ToolMetadataSchema]


class AuditLogEntrySchema(BaseModel):
    """Immutable audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID | None = None
    step_id: UUID | None = None
    approval_id: UUID | None = None
    actor_user_id: UUID | None = None
    actor_role: str
    event_type: str
    tool_name: str | None = None
    risk_level: str | None = None
    decision: str
    sanitized_input: dict[str, Any] | None = None
    sanitized_output: dict[str, Any] | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    created_at: datetime


class PaginatedAuditLogsResponse(BaseModel):
    """Paginated immutable audit logs."""

    items: list[AuditLogEntrySchema]
    total: int
    limit: int
    offset: int


class IntegrationsStatusResponse(BaseModel):
    """Non-secret integration provider status."""

    ai_provider: str
    configured_ai_provider: str
    gemini_configured: bool = False
    gemini_model: str = "gemini-2.5-flash"
    last_gemini_inference_at: datetime | None = None
    integrations_provider: str
    oauth_configured: bool = False
    token_encryption_configured: bool = False
    account_email: str | None = None
    granted_scopes: list[str] = Field(default_factory=list)
    token_expires_at: datetime | None = None
    auth_mode: str
    environment: str = "development"
    providers: dict[str, dict[str, Any]]


class AuthUserSchema(BaseModel):
    """Authenticated user profile returned to frontend."""

    id: UUID
    email: str
    full_name: str
    role: str
    auth_mode: str


class AuthSessionResponse(BaseModel):
    """Session bootstrap and login capabilities payload."""

    authenticated: bool
    environment: str
    local_dev_auth_enabled: bool
    google_oauth_configured: bool
    password_login_configured: bool
    csrf_token: str | None = None
    user: AuthUserSchema | None = None


class OwnerLoginRequest(BaseModel):
    """Payload for owner password login."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class OAuthStartResponse(BaseModel):
    """Google OAuth authorization initiation payload."""

    authorization_url: str
    state: str


class DashboardTrendPointSchema(BaseModel):
    """Single day bucket for execution trend."""

    label: str
    total: int
    completed: int
    failed: int


class DashboardCountItemSchema(BaseModel):
    """Distribution count item."""

    label: str
    count: int


class DashboardSummaryResponse(BaseModel):
    """Database-backed dashboard analytics summary."""

    total_runs: int
    completed_runs: int
    waiting_approval_runs: int
    failed_or_cancelled_runs: int
    pending_approvals: int
    registered_tools: int
    trend: list[DashboardTrendPointSchema]
    approval_distribution: list[DashboardCountItemSchema]
    tool_distribution: list[DashboardCountItemSchema]
