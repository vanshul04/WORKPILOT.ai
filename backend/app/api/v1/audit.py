"""Immutable audit log query endpoint."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import AuthenticatedUser, get_audit_service, get_current_user
from app.api.schemas import AuditLogEntrySchema, PaginatedAuditLogsResponse
from app.core.security import UserRole
from app.services.audit_service import DatabaseAuditService

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=PaginatedAuditLogsResponse)
def list_audit_logs(
    run_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    tool_name: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    audit: DatabaseAuditService = Depends(get_audit_service),
) -> PaginatedAuditLogsResponse:
    """Query chronological append-only audit logs with optional filters."""
    scope_user_id = user.id if (user.auth_mode == "session" and user.role != UserRole.ADMIN) else None
    items, total = audit.list_events(
        run_id=run_id,
        actor_user_id=scope_user_id,
        event_type=event_type,
        decision=decision,
        tool_name=tool_name,
        limit=limit,
        offset=offset,
    )
    return PaginatedAuditLogsResponse(
        items=[AuditLogEntrySchema.model_validate(entry) for entry in items],
        total=total,
        limit=limit,
        offset=offset,
    )
