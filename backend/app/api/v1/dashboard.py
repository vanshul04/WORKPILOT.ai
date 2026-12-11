"""Database-backed dashboard KPI and analytics endpoint (zero fabricated data)."""

from collections import defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthenticatedUser, get_current_user, get_tool_registry
from app.api.schemas import (
    DashboardCountItemSchema,
    DashboardSummaryResponse,
    DashboardTrendPointSchema,
)
from app.core.security import ApprovalStatus, UserRole
from app.db.models import ApprovalRequest, WorkflowRun, WorkflowStep
from app.db.session import get_db_session
from app.tools.registry import ToolRegistry

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> DashboardSummaryResponse:
    """Aggregate real KPI counts, approval breakdown, and tool distribution directly from DB."""
    scope_user_id = user.id if (user.auth_mode == "session" and user.role != UserRole.ADMIN) else None

    run_stmt = select(WorkflowRun.id, WorkflowRun.status, WorkflowRun.created_at)
    appr_stmt = select(ApprovalRequest.status)
    step_stmt = select(WorkflowStep.tool_name).where(WorkflowStep.tool_name.is_not(None))

    if scope_user_id is not None:
        run_stmt = run_stmt.where(WorkflowRun.user_id == scope_user_id)
        appr_stmt = appr_stmt.where(ApprovalRequest.requested_by_user_id == scope_user_id)
        step_stmt = step_stmt.join(WorkflowRun, WorkflowStep.run_id == WorkflowRun.id).where(
            WorkflowRun.user_id == scope_user_id
        )

    runs = list(db.execute(run_stmt.order_by(WorkflowRun.created_at.asc())).all())
    approvals = list(db.scalars(appr_stmt).all())
    tool_steps = list(db.scalars(step_stmt).all())

    completed_runs = sum(1 for _id, st, _dt in runs if st == "COMPLETED")
    waiting_runs = sum(1 for _id, st, _dt in runs if st == "WAITING_APPROVAL")
    failed_runs = sum(1 for _id, st, _dt in runs if st in ("FAILED", "CANCELLED"))
    pending_approvals = sum(1 for st in approvals if st == ApprovalStatus.PENDING.value)

    trend_map: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "completed": 0, "failed": 0})
    for _id, st, created_at in runs:
        label = created_at.strftime("%b %d")
        bucket = trend_map[label]
        bucket["total"] += 1
        if st == "COMPLETED":
            bucket["completed"] += 1
        if st in ("FAILED", "CANCELLED"):
            bucket["failed"] += 1

    appr_counts: dict[str, int] = defaultdict(int)
    for st in approvals:
        appr_counts[str(st)] += 1

    tool_counts: dict[str, int] = defaultdict(int)
    for tool_name in tool_steps:
        if tool_name:
            tool_counts[str(tool_name)] += 1

    return DashboardSummaryResponse(
        total_runs=len(runs),
        completed_runs=completed_runs,
        waiting_approval_runs=waiting_runs,
        failed_or_cancelled_runs=failed_runs,
        pending_approvals=pending_approvals,
        registered_tools=len(registry.list_metadata()),
        trend=[
            DashboardTrendPointSchema(
                label=label,
                total=vals["total"],
                completed=vals["completed"],
                failed=vals["failed"],
            )
            for label, vals in trend_map.items()
        ],
        approval_distribution=[
            DashboardCountItemSchema(label=label, count=count)
            for label, count in appr_counts.items()
            if count > 0
        ],
        tool_distribution=[
            DashboardCountItemSchema(label=label, count=count)
            for label, count in sorted(tool_counts.items(), key=lambda item: item[1], reverse=True)[:8]
        ],
    )
