"""Tests for calendar timezone conversion, DST handling, and evidence-grounded email validation."""

from datetime import date
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.grounding import (
    DelayedTaskEvidence,
    SpreadsheetEvidence,
    compose_grounded_delay_email,
    validate_email_against_evidence,
)
from app.core.security import ApprovalDecision, UserRole
from app.core.timezone_utils import convert_local_to_utc, parse_meeting_window_from_prompt
from app.db.models import User
from app.integrations.base import WorkspaceProviders
from app.services.approval_service import DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.permission_service import PermissionService
from app.tools.engine import ApprovalRequiredError, ExecutionContext, ToolExecutionEngine
from app.tools.workspace_tools import CreateEventInput, build_default_registry


def test_asia_kolkata_11_am_converts_to_0530_utc() -> None:
    window = convert_local_to_utc(
        local_date=date(2026, 12, 11),
        hour=11,
        minute=0,
        timezone_name="Asia/Kolkata",
        duration_minutes=30,
    )
    assert window.timezone == "Asia/Kolkata"
    assert window.start_iso == "2026-12-11T05:30:00Z"
    assert window.end_iso == "2026-12-11T06:00:00Z"
    assert window.local_start_iso == "2026-12-11T11:00:00+05:30"
    assert window.local_end_iso == "2026-12-11T11:30:00+05:30"


def test_prompt_parser_respects_explicit_timezone_and_dst_transitions() -> None:
    ist_window = parse_meeting_window_from_prompt(
        "Schedule a sync at 11 AM IST on 2026-12-11 for 45 minutes",
        default_timezone="UTC",
    )
    assert ist_window.timezone == "Asia/Kolkata"
    assert ist_window.start_iso == "2026-12-11T05:30:00Z"
    assert ist_window.end_iso == "2026-12-11T06:15:00Z"

    # Winter (EST: UTC-5) vs Summer (EDT: UTC-4) in America/New_York
    ny_winter = parse_meeting_window_from_prompt(
        "Schedule sync at 10:00 AM America/New_York on 2026-01-15 for 60 minutes"
    )
    assert ny_winter.start_iso == "2026-01-15T15:00:00Z"
    ny_summer = parse_meeting_window_from_prompt(
        "Schedule sync at 10:00 AM America/New_York on 2026-07-15 for 60 minutes"
    )
    assert ny_summer.start_iso == "2026-07-15T14:00:00Z"


def test_calendar_create_event_workflow_preserves_local_and_utc_times(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    approver = db_session.scalar(select(User).where(User.role == UserRole.APPROVER.value))
    assert operator is not None and approver is not None

    from app.db.models import WorkflowRun, WorkflowStep

    run = WorkflowRun(
        user_id=operator.id,
        user_prompt="Schedule meeting at 11 AM IST",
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
    approvals = DatabaseApprovalService(db_session, audit)
    engine = ToolExecutionEngine(build_default_registry(mock_providers), PermissionService(), approvals, audit)

    payload = {
        "title": "Q4 Delay Review",
        "start_iso": "2026-12-11T11:00:00+05:30",
        "end_iso": "2026-12-11T11:30:00+05:30",
        "timezone": "Asia/Kolkata",
        "attendees": ["elena.vance@workpilot.example"],
    }
    ctx = ExecutionContext(user_id=operator.id, user_role=UserRole.OPERATOR, run_id=run.id, step_id=step.id)
    with pytest.raises(ApprovalRequiredError) as exc:
        engine.execute_tool("calendar.create_event", payload, ctx)

    req = approvals.get_approval(exc.value.approval_id)
    assert req.proposed_args["start_iso"] == "2026-12-11T05:30:00Z"
    assert req.proposed_args["local_start_iso"] == "2026-12-11T11:00:00+05:30"
    assert req.proposed_args["timezone"] == "Asia/Kolkata"

    approvals.decide_approval(
        approval_id=req.id,
        reviewer_id=approver.id,
        reviewer_role=UserRole.APPROVER,
        decision=ApprovalDecision.APPROVE,
    )
    out = engine.execute_tool(
        "calendar.create_event",
        payload,
        ExecutionContext(
            user_id=operator.id,
            user_role=UserRole.OPERATOR,
            run_id=run.id,
            step_id=step.id,
            approval_id=req.id,
        ),
    )
    assert out["start_iso"] == "2026-12-11T05:30:00Z"
    assert out["local_start_iso"] == "2026-12-11T11:00:00+05:30"
    assert out["timezone"] == "Asia/Kolkata"


def test_email_grounding_validator_prevents_false_no_delay_claims() -> None:
    evidence = SpreadsheetEvidence(
        spreadsheet_retrieved=True,
        spreadsheet_id="sheet-q4-launch",
        total_rows=5,
        delayed_tasks=[
            DelayedTaskEvidence(
                task_id="T-101",
                task_name="Finalize OAuth Threat Model",
                owner="Marcus Lee",
                due_date="2026-12-08",
                status="DELAYED",
                notes="Waiting on pen-test scope",
            ),
            DelayedTaskEvidence(
                task_id="T-103",
                task_name="Customer Onboarding Runbook",
                owner="Elena Vance",
                due_date="2026-12-07",
                status="DELAYED",
                notes="Blocked on screenshots",
            ),
        ],
    )

    subject, body = compose_grounded_delay_email(evidence)
    assert "T-101" in body and "T-103" in body
    assert "Marcus Lee" in body and "Elena Vance" in body

    with pytest.raises(ValueError, match="falsely claims no delays"):
        validate_email_against_evidence(
            subject="Status",
            body="Good news, no delayed tasks were found.",
            evidence=evidence,
        )

    with pytest.raises(ValueError, match="omitted retrieved delayed task"):
        validate_email_against_evidence(
            subject="Status",
            body="Only T-101 is delayed.",
            evidence=evidence,
        )
