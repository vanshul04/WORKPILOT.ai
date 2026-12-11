"""Category C: Workspace tool registration, execution, strict validation, timeouts, and retries."""

import time
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import RiskLevel, UserRole, compute_args_hash
from app.db.models import User, WorkflowRun, WorkflowStep
from app.integrations.base import TransientProviderError, WorkspaceProviders
from app.services.approval_service import DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.permission_service import PermissionService
from app.tools.base import BaseTool, StrictToolInput, ToolOutput
from app.tools.engine import (
    ExecutionContext,
    ToolExecutionEngine,
    ToolExecutionTimeoutError,
)
from app.tools.registry import ToolRegistry
from app.tools.workspace_tools import build_default_registry


def _make_context(db_session: Session, role: UserRole = UserRole.OPERATOR) -> ExecutionContext:
    user = db_session.scalar(select(User).where(User.role == role.value))
    assert user is not None
    run = WorkflowRun(
        user_id=user.id,
        user_prompt="Tool test",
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
    return ExecutionContext(user_id=user.id, user_role=role, run_id=run.id, step_id=step.id)


def test_all_nine_tools_are_registered(mock_providers: WorkspaceProviders) -> None:
    registry = build_default_registry(mock_providers)
    names = {meta["name"] for meta in registry.list_metadata()}
    assert names == {
        "sheets.list_spreadsheets",
        "sheets.get_spreadsheet_rows",
        "sheets.update_cells",
        "gmail.list_messages",
        "gmail.get_message",
        "gmail.create_draft",
        "gmail.send_message",
        "calendar.list_events",
        "calendar.create_event",
    }


def test_sheets_gmail_calendar_tools_execute_with_mock_providers(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    registry = build_default_registry(mock_providers)
    audit = DatabaseAuditService(db_session)
    approvals = DatabaseApprovalService(db_session, audit)
    engine = ToolExecutionEngine(registry, PermissionService(), approvals, audit)

    # 1. Sheets list & get rows
    ctx1 = _make_context(db_session)
    sheets = engine.execute_tool("sheets.list_spreadsheets", {}, ctx1)
    assert any(s["spreadsheet_id"] == "sheet-q4-launch" for s in sheets["spreadsheets"])

    ctx2 = _make_context(db_session)
    rows = engine.execute_tool(
        "sheets.get_spreadsheet_rows",
        {"spreadsheet_id": "sheet-q4-launch", "range_name": "Tasks!A1:F20"},
        ctx2,
    )
    statuses = [r[4] for r in rows["rows"]]
    assert "DELAYED" in statuses and "COMPLETED" in statuses and "PENDING" in statuses

    # 2. Gmail list, get, create_draft
    ctx3 = _make_context(db_session)
    msgs = engine.execute_tool("gmail.list_messages", {"query": "Q4"}, ctx3)
    assert len(msgs["messages"]) >= 1

    ctx4 = _make_context(db_session)
    detail = engine.execute_tool("gmail.get_message", {"message_id": "mock-msg-001"}, ctx4)
    assert "Q4 Launch Tracker" in detail["message"]["body"]

    ctx5 = _make_context(db_session)
    draft = engine.execute_tool(
        "gmail.create_draft",
        {"to": ["elena.vance@workpilot.example"], "subject": "Update", "body": "Draft body"},
        ctx5,
    )
    assert draft["status"] == "DRAFT_CREATED"

    # 3. Calendar list_events
    ctx6 = _make_context(db_session)
    events = engine.execute_tool(
        "calendar.list_events",
        {"start_iso": "2026-12-10T00:00:00Z", "end_iso": "2026-12-15T00:00:00Z"},
        ctx6,
    )
    assert len(events["events"]) >= 2

    # 4. Sensitive tools (update_cells, send_message, create_event) execute ONLY after approval
    from app.core.security import ApprovalDecision
    from app.tools.engine import ApprovalRequiredError

    approver = db_session.scalar(select(User).where(User.role == UserRole.APPROVER.value))
    assert approver is not None

    for tool_name, payload in (
        ("sheets.update_cells", {"spreadsheet_id": "sheet-q4-launch", "range_name": "Tasks!E2:E2", "values": [["ESCALATED"]]}),
        ("gmail.send_message", {"to": ["elena.vance@workpilot.example"], "subject": "Sent", "body": "Hello"}),
        (
            "calendar.create_event",
            {
                "title": "Follow-up",
                "start_iso": "2026-12-11T15:00:00Z",
                "end_iso": "2026-12-11T15:30:00Z",
                "attendees": ["elena.vance@workpilot.example"],
            },
        ),
    ):
        ctx = _make_context(db_session)
        with pytest.raises(ApprovalRequiredError) as exc_info:
            engine.execute_tool(tool_name, payload, ctx)
        approval_id = exc_info.value.approval_id

        approvals.decide_approval(
            approval_id=approval_id,
            reviewer_id=approver.id,
            reviewer_role=UserRole.APPROVER,
            decision=ApprovalDecision.APPROVE,
        )
        approved_ctx = ExecutionContext(
            user_id=ctx.user_id,
            user_role=ctx.user_role,
            run_id=ctx.run_id,
            step_id=ctx.step_id,
            approval_id=approval_id,
        )
        out = engine.execute_tool(tool_name, payload, approved_ctx)
        assert out["status"] in ("UPDATED", "SENT", "CONFIRMED")


def test_strict_schema_validation_rejects_extra_and_invalid_fields(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    registry = build_default_registry(mock_providers)
    audit = DatabaseAuditService(db_session)
    approvals = DatabaseApprovalService(db_session, audit)
    engine = ToolExecutionEngine(registry, PermissionService(), approvals, audit)
    ctx = _make_context(db_session)

    # Extra unexpected parameter rejected
    with pytest.raises(ValueError):
        engine.execute_tool("gmail.list_messages", {"query": "x", "unexpected_flag": True}, ctx)

    # Invalid email rejected
    with pytest.raises(ValueError):
        engine.execute_tool(
            "gmail.create_draft",
            {"to": ["not-an-email"], "subject": "Hi", "body": "Hello"},
            ctx,
        )

    # Invalid calendar time range (end <= start) rejected
    with pytest.raises(ValueError):
        engine.execute_tool(
            "calendar.create_event",
            {
                "title": "Bad Meeting",
                "start_iso": "2026-12-11T15:00:00Z",
                "end_iso": "2026-12-11T14:00:00Z",
            },
            ctx,
        )


def test_tool_timeout_and_transient_read_retry(db_session: Session) -> None:
    class _EmptyInput(StrictToolInput):
        pass

    class _Out(ToolOutput):
        ok: bool

    class _FlakyReadTool(BaseTool[_EmptyInput, _Out]):
        name = "test.flaky_read"
        provider = "test"
        description = "Fails once transiently then succeeds."
        risk_level = RiskLevel.READ
        allowed_roles = frozenset({UserRole.OPERATOR})
        input_schema = _EmptyInput
        output_schema = _Out
        calls = 0

        def execute(self, args: _EmptyInput) -> _Out:
            self.calls += 1
            if self.calls == 1:
                raise TransientProviderError("Temporary network glitch")
            return _Out(ok=True)

    class _SlowReadTool(BaseTool[_EmptyInput, _Out]):
        name = "test.slow_read"
        provider = "test"
        description = "Sleeps past timeout."
        risk_level = RiskLevel.READ
        allowed_roles = frozenset({UserRole.OPERATOR})
        input_schema = _EmptyInput
        output_schema = _Out

        def execute(self, args: _EmptyInput) -> _Out:
            time.sleep(0.3)
            return _Out(ok=True)

    reg = ToolRegistry()
    flaky = _FlakyReadTool()
    reg.register(flaky)
    reg.register(_SlowReadTool())

    audit = DatabaseAuditService(db_session)
    engine = ToolExecutionEngine(
        reg,
        PermissionService(),
        DatabaseApprovalService(db_session, audit),
        audit,
        timeout_seconds=0.08,
        max_retries=1,
    )

    out = engine.execute_tool("test.flaky_read", {}, _make_context(db_session))
    assert out == {"ok": True}
    assert flaky.calls == 2

    with pytest.raises(ToolExecutionTimeoutError):
        engine.execute_tool("test.slow_read", {}, _make_context(db_session))
