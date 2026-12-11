"""Human-in-the-loop approval inspection and decision endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import (
    AuthenticatedUser,
    get_approval_service,
    get_current_user,
    get_workflow_service,
    require_roles,
)
from app.api.schemas import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalDetailResponse,
    ApprovalOutcomeSchema,
    ApprovalSummarySchema,
    ExecutedStepOutcomeSchema,
    PaginatedApprovalsResponse,
)
from app.core.security import ApprovalStatus, UserRole
from app.services.approval_service import (
    ApprovalAuthorizationError,
    ApprovalConflictError,
    ApprovalNotFoundError,
    ApprovalVerificationError,
    DatabaseApprovalService,
)
from app.services.workflow_service import RunNotFoundError, WorkflowService

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=PaginatedApprovalsResponse)
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    run_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    service: DatabaseApprovalService = Depends(get_approval_service),
) -> PaginatedApprovalsResponse:
    """List approval requests, optionally filtered by status or run_id."""
    scope_user_id = user.id if (user.auth_mode == "session" and user.role == UserRole.OPERATOR) else None
    items, total = service.list_approvals(
        status=status_filter,
        run_id=run_id,
        requested_by_user_id=scope_user_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedApprovalsResponse(
        items=[ApprovalDetailResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{approval_id}", response_model=ApprovalDetailResponse)
def get_approval(
    approval_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: DatabaseApprovalService = Depends(get_approval_service),
) -> ApprovalDetailResponse:
    """Inspect full payload, rationale, hash, and expiration of an approval request."""
    try:
        req = service.get_approval(approval_id)
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if user.auth_mode == "session" and user.role == UserRole.OPERATOR and req.requested_by_user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to another user's approval request.")
    return ApprovalDetailResponse.model_validate(req)


@router.post("/{approval_id}/decision", response_model=ApprovalDecisionResponse)
def decide_approval(
    approval_id: UUID,
    body: ApprovalDecisionRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.APPROVER, UserRole.ADMIN)),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> ApprovalDecisionResponse:
    """Approve or reject a pending sensitive action and resume the paused workflow."""
    try:
        approval, run, step = workflow_service.decide_approval_and_resume(
            approval_id=approval_id,
            reviewer_id=user.id,
            reviewer_role=user.role,
            decision=body.decision,
            note=body.note,
        )
    except ApprovalAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ApprovalNotFoundError, RunNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ApprovalConflictError, ApprovalVerificationError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    pending = [
        ApprovalSummarySchema.model_validate(req)
        for req in run.approval_requests
        if req.status == ApprovalStatus.PENDING.value
    ]
    executed_step = (
        ExecutedStepOutcomeSchema(
            tool_name=step.tool_name,
            status=step.status,
            sanitized_output=step.sanitized_output,
            error_message=step.error_message,
        )
        if step is not None
        else None
    )
    return ApprovalDecisionResponse(
        approval=ApprovalOutcomeSchema(
            id=approval.id,
            status=approval.status,
            decided_at=approval.decided_at,
            consumed_at=approval.consumed_at,
        ),
        run_status=run.status,
        final_summary=run.final_summary,
        executed_step=executed_step,
        pending_approvals=pending,
    )
