"""Category D: Database-backed approval enforcement, expiry, tampering, replay, and RBAC tests."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ApprovalDecision, ApprovalStatus, UserRole, compute_args_hash
from app.db.models import ApprovalRequest, User, WorkflowRun, WorkflowStep, utcnow
from app.integrations.base import WorkspaceProviders
from app.services.approval_service import (
    ApprovalAuthorizationError,
    ApprovalConflictError,
    ApprovalVerificationError,
    DatabaseApprovalService,
)
from app.services.audit_service import DatabaseAuditService
from app.services.permission_service import PermissionService
from app.tools.engine import ApprovalRequiredError, ExecutionContext, ToolExecutionEngine
from app.tools.workspace_tools import build_default_registry


def _setup_pending_send(
    db_session: Session, providers: WorkspaceProviders
) -> tuple[ToolExecutionEngine, DatabaseApprovalService, ExecutionContext, dict[str, object], User, User]:
    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    approver = db_session.scalar(select(User).where(User.role == UserRole.APPROVER.value))
    assert operator is not None and approver is not None

    run = WorkflowRun(
        user_id=operator.id,
        user_prompt="Send email",
        status="RUNNING",
        ai_provider="mock",
        integration_provider="mock",
        graph_state={},
    )
    db_session.add(run)
    db_session.flush()
    step = WorkflowStep(run_id=run.id, step_index=0, step_type="TOOL_CALL", status="RUNNING")
    db_session.add(step)
    db_session.commit()

    audit = DatabaseAuditService(db_session)
    approvals = DatabaseApprovalService(db_session, audit, PermissionService(), ttl_seconds=3600)
    engine = ToolExecutionEngine(build_default_registry(providers), PermissionService(), approvals, audit)
    ctx = ExecutionContext(user_id=operator.id, user_role=UserRole.OPERATOR, run_id=run.id, step_id=step.id)
    payload = {"to": ["pm@workpilot.example"], "subject": "Status", "body": "Update body"}
    return engine, approvals, ctx, payload, operator, approver


def test_sensitive_write_blocked_without_approval_and_single_use_consumed(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    engine, approvals, ctx, payload, _op, approver = _setup_pending_send(db_session, mock_providers)

    with pytest.raises(ApprovalRequiredError) as exc:
        engine.execute_tool("gmail.send_message", payload, ctx)
    approval_id = exc.value.approval_id
    assert len(mock_providers.gmail.sent_messages) == 0

    approvals.decide_approval(
        approval_id=approval_id,
        reviewer_id=approver.id,
        reviewer_role=UserRole.APPROVER,
        decision=ApprovalDecision.APPROVE,
        note="Looks good",
    )

    approved_ctx = ExecutionContext(
        user_id=ctx.user_id,
        user_role=ctx.user_role,
        run_id=ctx.run_id,
        step_id=ctx.step_id,
        approval_id=approval_id,
    )
    res = engine.execute_tool("gmail.send_message", payload, approved_ctx)
    assert res["status"] == "SENT"
    assert len(mock_providers.gmail.sent_messages) == 1

    # Replay attempt with already-CONSUMED approval must fail
    with pytest.raises(ApprovalVerificationError):
        engine.execute_tool("gmail.send_message", payload, approved_ctx)
    assert len(mock_providers.gmail.sent_messages) == 1


def test_approval_prevents_tampering_expiry_rejection_and_unauthorized_decision(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    engine, approvals, ctx, payload, operator, approver = _setup_pending_send(db_session, mock_providers)

    with pytest.raises(ApprovalRequiredError) as exc:
        engine.execute_tool("gmail.send_message", payload, ctx)
    approval_id = exc.value.approval_id

    # Operator cannot approve their own sensitive operation
    with pytest.raises(ApprovalAuthorizationError):
        approvals.decide_approval(
            approval_id=approval_id,
            reviewer_id=operator.id,
            reviewer_role=UserRole.OPERATOR,
            decision=ApprovalDecision.APPROVE,
        )

    # Approve properly
    approvals.decide_approval(
        approval_id=approval_id,
        reviewer_id=approver.id,
        reviewer_role=UserRole.APPROVER,
        decision=ApprovalDecision.APPROVE,
    )

    # Cannot decide a second time (conflict)
    with pytest.raises(ApprovalConflictError):
        approvals.decide_approval(
            approval_id=approval_id,
            reviewer_id=approver.id,
            reviewer_role=UserRole.APPROVER,
            decision=ApprovalDecision.REJECT,
        )

    # Modified payload after approval must be rejected (hash mismatch)
    tampered_payload = {**payload, "to": ["attacker@evil.example"]}
    tampered_ctx = ExecutionContext(
        user_id=ctx.user_id,
        user_role=ctx.user_role,
        run_id=ctx.run_id,
        step_id=ctx.step_id,
        approval_id=approval_id,
    )
    with pytest.raises(ApprovalVerificationError):
        engine.execute_tool("gmail.send_message", tampered_payload, tampered_ctx)
    assert len(mock_providers.gmail.sent_messages) == 0


def test_expired_and_rejected_approvals_cannot_execute(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    engine, approvals, ctx, payload, _op, approver = _setup_pending_send(db_session, mock_providers)

    # 1. Expired approval
    with pytest.raises(ApprovalRequiredError) as exc:
        engine.execute_tool("gmail.send_message", payload, ctx)
    expired_id = exc.value.approval_id

    req = approvals.get_approval(expired_id)
    req.expires_at = utcnow() - timedelta(minutes=5)
    db_session.commit()

    with pytest.raises(ApprovalConflictError):
        approvals.decide_approval(
            approval_id=expired_id,
            reviewer_id=approver.id,
            reviewer_role=UserRole.APPROVER,
            decision=ApprovalDecision.APPROVE,
        )
    assert approvals.get_approval(expired_id).status == ApprovalStatus.EXPIRED.value

    # 2. Rejected approval
    engine2, approvals2, ctx2, payload2, _op2, approver2 = _setup_pending_send(db_session, mock_providers)
    with pytest.raises(ApprovalRequiredError) as exc2:
        engine2.execute_tool("gmail.send_message", payload2, ctx2)
    rejected_id = exc2.value.approval_id

    approvals2.decide_approval(
        approval_id=rejected_id,
        reviewer_id=approver2.id,
        reviewer_role=UserRole.APPROVER,
        decision=ApprovalDecision.REJECT,
        note="Do not send externally.",
    )
    rejected_ctx = ExecutionContext(
        user_id=ctx2.user_id,
        user_role=ctx2.user_role,
        run_id=ctx2.run_id,
        step_id=ctx2.step_id,
        approval_id=rejected_id,
    )
    with pytest.raises(ApprovalVerificationError):
        engine2.execute_tool("gmail.send_message", payload2, rejected_ctx)
    assert len(mock_providers.gmail.sent_messages) == 0
