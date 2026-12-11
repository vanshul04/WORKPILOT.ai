"""Workflow runs REST and Server-Sent Events (SSE) endpoints."""

import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.agent.orchestrator import RunStatus
from app.api.deps import AuthenticatedUser, get_current_user, get_workflow_service, require_roles
from app.api.schemas import (
    ApprovalSummarySchema,
    CreateRunRequest,
    PaginatedRunsResponse,
    ResetHistoryResponse,
    WorkflowRunResponse,
    WorkflowStepSchema,
)
from app.core.security import ApprovalStatus, UserRole
from app.db.models import WorkflowRun
from app.services.event_bus import get_event_bus
from app.services.workflow_service import RunNotFoundError, WorkflowConflictError, WorkflowService

router = APIRouter(prefix="/runs", tags=["runs"])


def _serialize_run(run: WorkflowRun) -> WorkflowRunResponse:
    pending = [
        ApprovalSummarySchema.model_validate(req)
        for req in run.approval_requests
        if req.status == ApprovalStatus.PENDING.value
    ]
    steps = [WorkflowStepSchema.model_validate(step) for step in run.steps]
    return WorkflowRunResponse(
        id=run.id,
        user_id=run.user_id,
        status=run.status,
        user_prompt=run.user_prompt,
        ai_provider=run.ai_provider,
        integration_provider=run.integration_provider,
        final_summary=run.final_summary,
        error_message=run.error_message,
        steps=steps,
        pending_approvals=pending,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


@router.post("", response_model=WorkflowRunResponse, status_code=status.HTTP_201_CREATED)
def create_run(
    body: CreateRunRequest,
    user: AuthenticatedUser = Depends(require_roles(UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN)),
    service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowRunResponse:
    """Create and execute a new workflow run from a natural-language prompt."""
    run = service.create_and_start_run(
        user_id=user.id,
        user_role=user.role,
        prompt=body.prompt.strip(),
    )
    return _serialize_run(run)


@router.get("", response_model=PaginatedRunsResponse)
def list_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    service: WorkflowService = Depends(get_workflow_service),
) -> PaginatedRunsResponse:
    """List workflow runs with pagination and optional status filter."""
    scope_user_id = user.id if (user.auth_mode == "session" and user.role != UserRole.ADMIN) else None
    items, total = service.list_runs(
        status=status_filter,
        user_id=scope_user_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedRunsResponse(
        items=[_serialize_run(r) for r in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.delete("/completed", response_model=ResetHistoryResponse)
def reset_completed_history(
    user: AuthenticatedUser = Depends(require_roles(UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN)),
    service: WorkflowService = Depends(get_workflow_service),
) -> ResetHistoryResponse:
    """Delete all previously COMPLETED workflow runs while preserving active, failed, and audit records."""
    scope_user_id = user.id if (user.auth_mode == "session" and user.role != UserRole.ADMIN) else None
    deleted = service.delete_completed_history(
        actor_id=user.id,
        actor_role=user.role,
        user_scope_id=scope_user_id,
    )
    msg = (
        f"Cleared {deleted} completed workflow run(s) from history."
        if deleted > 0
        else "No completed workflow runs found to clear."
    )
    return ResetHistoryResponse(deleted_count=deleted, message=msg)


@router.get("/{run_id}", response_model=WorkflowRunResponse)
def get_run(
    run_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowRunResponse:
    """Retrieve a single workflow run with steps and pending approvals."""
    try:
        run = service.get_run(run_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if user.auth_mode == "session" and user.role != UserRole.ADMIN and run.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to another user's workflow run.")
    return _serialize_run(run)


@router.post("/{run_id}/cancel", response_model=WorkflowRunResponse)
def cancel_run(
    run_id: UUID,
    user: AuthenticatedUser = Depends(require_roles(UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN)),
    service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowRunResponse:
    """Cancel an active or paused workflow run."""
    try:
        existing = service.get_run(run_id)
        if user.auth_mode == "session" and user.role != UserRole.ADMIN and existing.user_id != user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to cancel another user's workflow run.")
        run = service.cancel_run(run_id=run_id, actor_id=user.id, actor_role=user.role)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _serialize_run(run)


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    request: Request,
    follow: bool = Query(default=True, description="Keep stream open for live events on active runs."),
    user: AuthenticatedUser = Depends(get_current_user),
    service: WorkflowService = Depends(get_workflow_service),
) -> StreamingResponse:
    """Stream Server-Sent Events (SSE) for a workflow run's execution progress."""
    try:
        run = service.get_run(run_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if user.auth_mode == "session" and user.role != UserRole.ADMIN and run.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to stream another user's workflow run.")

    historical_events = list((run.graph_state or {}).get("events", []))
    terminal_statuses = {
        RunStatus.COMPLETED.value,
        RunStatus.FAILED.value,
        RunStatus.CANCELLED.value,
        RunStatus.REJECTED.value,
    }
    is_terminal = run.status in terminal_statuses

    async def event_generator():
        bus = get_event_bus()
        sub = bus.subscribe(run_id) if (follow and not is_terminal) else None
        try:
            for evt in historical_events:
                event_name = evt.get("event", "workflow.event")
                yield f"event: {event_name}\ndata: {json.dumps(evt)}\n\n"

            if not follow or is_terminal or sub is None:
                return

            _, queue = sub
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    event_name = evt.get("event", "workflow.event")
                    yield f"event: {event_name}\ndata: {json.dumps(evt)}\n\n"
                    if event_name in ("workflow.completed", "workflow.failed"):
                        break
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            if sub is not None:
                bus.unsubscribe(run_id, sub)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
