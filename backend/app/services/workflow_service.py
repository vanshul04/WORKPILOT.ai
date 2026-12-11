"""Workflow application service coordinating LangGraph orchestration and persistence."""

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.agent.orchestrator import LangGraphAgentOrchestrator, RunStatus
from app.ai.provider import AIProvider
from app.core.config import Settings
from app.core.security import ApprovalDecision, ApprovalStatus, PolicyDecision, UserRole
from app.db.models import AgentCheckpoint, ApprovalRequest, AuditLog, WorkflowRun, WorkflowStep, utcnow
from app.services.approval_service import ApprovalConflictError, DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.event_bus import WorkflowEventBus, get_event_bus
from app.services.permission_service import PermissionService
from app.tools.engine import ToolExecutionEngine
from app.tools.registry import ToolRegistry


class RunNotFoundError(LookupError):
    """Raised when a requested workflow run does not exist."""


class WorkflowConflictError(RuntimeError):
    """Raised when a workflow run cannot transition from its current state."""


class WorkflowService:
    """Application-layer facade orchestrating workflow runs, cancellations, and approval resumes."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        ai_provider: AIProvider,
        registry: ToolRegistry,
        audit_service: DatabaseAuditService,
        approval_service: DatabaseApprovalService,
        permission_service: PermissionService,
        event_bus: WorkflowEventBus | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._ai = ai_provider
        self._registry = registry
        self._audit = audit_service
        self._approvals = approval_service
        self._permissions = permission_service
        self._event_bus = event_bus or get_event_bus()

    def _build_orchestrator(self) -> LangGraphAgentOrchestrator:
        engine = ToolExecutionEngine(
            registry=self._registry,
            permission_service=self._permissions,
            approval_service=self._approvals,
            audit_service=self._audit,
            timeout_seconds=self._settings.tool_execution_timeout_seconds,
            max_retries=self._settings.tool_max_retries,
        )
        return LangGraphAgentOrchestrator(
            db=self._db,
            ai_provider=self._ai,
            registry=self._registry,
            tool_engine=engine,
            event_bus=self._event_bus,
            max_steps=self._settings.max_workflow_steps,
        )

    def create_and_start_run(self, *, user_id: UUID, user_role: UserRole, prompt: str) -> WorkflowRun:
        """Create a persistent WorkflowRun and execute LangGraph until completion or approval pause."""
        run = WorkflowRun(
            user_id=user_id,
            user_prompt=prompt,
            status=RunStatus.PENDING.value,
            ai_provider=self._ai.provider_name,
            integration_provider=self._settings.integrations_provider.value,
            graph_state={},
        )
        self._db.add(run)
        self._db.commit()
        self._db.refresh(run)

        orchestrator = self._build_orchestrator()
        orchestrator.start_run(
            run_id=run.id,
            user_id=user_id,
            user_role=user_role.value,
            prompt=prompt,
        )
        return self.get_run(run.id)

    def get_run(self, run_id: UUID) -> WorkflowRun:
        """Load a WorkflowRun with eager-loaded steps and approval requests."""
        stmt = (
            select(WorkflowRun)
            .where(WorkflowRun.id == run_id)
            .options(
                selectinload(WorkflowRun.steps),
                selectinload(WorkflowRun.approval_requests),
            )
        )
        run = self._db.scalar(stmt)
        if run is None:
            raise RunNotFoundError(f"Workflow run '{run_id}' not found.")
        return run

    def list_runs(
        self,
        *,
        status: str | None = None,
        user_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[WorkflowRun], int]:
        """List workflow runs with pagination, optional status filter, and optional user scoping."""
        stmt = select(WorkflowRun).options(
            selectinload(WorkflowRun.steps),
            selectinload(WorkflowRun.approval_requests),
        )
        count_stmt = select(func.count()).select_from(WorkflowRun)

        if user_id is not None:
            stmt = stmt.where(WorkflowRun.user_id == user_id)
            count_stmt = count_stmt.where(WorkflowRun.user_id == user_id)
        if status:
            stmt = stmt.where(WorkflowRun.status == status)
            count_stmt = count_stmt.where(WorkflowRun.status == status)

        total = int(self._db.scalar(count_stmt) or 0)
        items = list(
            self._db.scalars(
                stmt.order_by(WorkflowRun.created_at.desc()).limit(limit).offset(offset)
            ).all()
        )
        return items, total

    def cancel_run(self, *, run_id: UUID, actor_id: UUID, actor_role: UserRole) -> WorkflowRun:
        """Cancel an active or paused workflow run and expire pending approvals."""
        run = self.get_run(run_id)
        if run.status in (
            RunStatus.COMPLETED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELLED.value,
        ):
            raise WorkflowConflictError(f"Workflow run is already '{run.status}'.")

        now = utcnow()
        run.status = RunStatus.CANCELLED.value
        run.completed_at = now
        run.final_summary = "Workflow cancelled by operator."

        state = dict(run.graph_state or {})
        state["status"] = RunStatus.CANCELLED.value
        events = list(state.get("events", []))
        cancel_event = {
            "event": "workflow.failed",
            "run_id": str(run_id),
            "timestamp": now.isoformat(),
            "data": {"status": RunStatus.CANCELLED.value, "reason": "Cancelled by operator."},
        }
        events.append(cancel_event)
        state["events"] = events
        run.graph_state = state

        self._db.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.run_id == run_id,
                ApprovalRequest.status == ApprovalStatus.PENDING.value,
            )
            .values(status=ApprovalStatus.EXPIRED.value)
            .execution_options(synchronize_session=False)
        )
        self._db.commit()
        self._event_bus.publish(run_id, cancel_event)

        self._audit.record_event(
            run_id=run_id,
            step_id=None,
            actor_user_id=actor_id,
            actor_role=actor_role,
            event_type="WORKFLOW_CANCELLED",
            tool_name=None,
            risk_level=None,
            decision=PolicyDecision.ALLOW,
        )
        return self.get_run(run_id)

    def decide_approval_and_resume(
        self,
        *,
        approval_id: UUID,
        reviewer_id: UUID,
        reviewer_role: UserRole,
        decision: ApprovalDecision,
        note: str | None = None,
    ) -> tuple[ApprovalRequest, WorkflowRun, WorkflowStep | None]:
        """Record human decision on an ApprovalRequest and resume the paused LangGraph run."""
        req = self._approvals.get_approval(approval_id)
        run = self.get_run(req.run_id)
        if run.status == RunStatus.CANCELLED.value:
            raise ApprovalConflictError("Cannot decide approval for a cancelled workflow run.")

        decided = self._approvals.decide_approval(
            approval_id=approval_id,
            reviewer_id=reviewer_id,
            reviewer_role=reviewer_role,
            decision=decision,
            note=note,
        )

        orchestrator = self._build_orchestrator()
        orchestrator.resume_after_approval(
            run_id=decided.run_id,
            approval_id=decided.id,
            approved=(decision == ApprovalDecision.APPROVE),
            note=note,
        )

        self._db.expire_all()
        updated_approval = self._approvals.get_approval(approval_id)
        updated_run = self.get_run(decided.run_id)
        target_step = next((s for s in updated_run.steps if s.id == updated_approval.step_id), None)
        return updated_approval, updated_run, target_step

    def delete_completed_history(
        self,
        *,
        actor_id: UUID,
        actor_role: UserRole,
        user_scope_id: UUID | None = None,
    ) -> int:
        """Delete only COMPLETED workflow runs and their steps/approvals/checkpoints, preserving audit logs."""
        stmt = select(WorkflowRun.id).where(WorkflowRun.status == RunStatus.COMPLETED.value)
        if user_scope_id is not None:
            stmt = stmt.where(WorkflowRun.user_id == user_scope_id)

        completed_run_ids = list(self._db.scalars(stmt).all())
        if not completed_run_ids:
            return 0

        try:
            step_ids = list(
                self._db.scalars(
                    select(WorkflowStep.id).where(WorkflowStep.run_id.in_(completed_run_ids))
                ).all()
            )
            approval_ids = list(
                self._db.scalars(
                    select(ApprovalRequest.id).where(ApprovalRequest.run_id.in_(completed_run_ids))
                ).all()
            )

            # Preserve immutable audit_logs by clearing nullable run/step/approval FK links prior to deletion.
            self._db.execute(
                update(AuditLog)
                .where(AuditLog.run_id.in_(completed_run_ids))
                .values(run_id=None, step_id=None, approval_id=None)
                .execution_options(synchronize_session=False)
            )
            if step_ids:
                self._db.execute(
                    update(AuditLog)
                    .where(AuditLog.step_id.in_(step_ids))
                    .values(step_id=None)
                    .execution_options(synchronize_session=False)
                )
            if approval_ids:
                self._db.execute(
                    update(AuditLog)
                    .where(AuditLog.approval_id.in_(approval_ids))
                    .values(approval_id=None)
                    .execution_options(synchronize_session=False)
                )

            self._db.execute(
                delete(AgentCheckpoint).where(AgentCheckpoint.run_id.in_(completed_run_ids))
            )
            self._db.execute(
                delete(ApprovalRequest).where(ApprovalRequest.run_id.in_(completed_run_ids))
            )
            self._db.execute(
                delete(WorkflowStep).where(WorkflowStep.run_id.in_(completed_run_ids))
            )
            result = self._db.execute(
                delete(WorkflowRun).where(
                    WorkflowRun.id.in_(completed_run_ids),
                    WorkflowRun.status == RunStatus.COMPLETED.value,
                )
            )
            deleted_count = int(result.rowcount or len(completed_run_ids))
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

        self._audit.record_event(
            run_id=None,
            step_id=None,
            actor_user_id=actor_id,
            actor_role=actor_role,
            event_type="WORKFLOW_HISTORY_RESET",
            tool_name=None,
            risk_level=None,
            decision=PolicyDecision.ALLOW,
            sanitized_output={"deleted_count": deleted_count},
        )
        return deleted_count
