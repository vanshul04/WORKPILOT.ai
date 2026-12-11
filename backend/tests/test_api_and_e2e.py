"""Category F & End-to-End Acceptance Tests: FastAPI endpoints, SSE, RBAC, and full HITL workflows."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.integrations.base import WorkspaceProviders


CANONICAL_PROMPT = (
    "Check my project tracker, identify delayed tasks, draft an email to the project manager "
    "explaining the delays, and schedule a follow-up meeting."
)


def test_health_tools_and_integrations_status_endpoints(api_client: TestClient) -> None:
    health = api_client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert body["ai_provider"] == "mock"
    assert body["integrations_provider"] == "mock"
    assert "X-Request-Id" in health.headers

    tools_resp = api_client.get("/api/v1/tools")
    assert tools_resp.status_code == 200
    tool_names = {t["name"] for t in tools_resp.json()["items"]}
    assert len(tool_names) == 9
    assert "gmail.send_message" in tool_names
    assert "calendar.create_event" in tool_names

    status_resp = api_client.get("/api/v1/integrations/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["integrations_provider"] == "mock"
    assert status_data["providers"]["gmail"]["credentials_required"] is False


def test_api_rbac_and_error_envelopes(api_client: TestClient) -> None:
    # Viewer cannot start workflow runs
    forbidden = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "viewer"},
        json={"prompt": "Check project tracker"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    # Validation error (too short prompt)
    bad_req = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": "hi"},
    )
    assert bad_req.status_code == 422
    assert bad_req.json()["error"]["code"] == "VALIDATION_ERROR"

    # Unknown run returns 404
    not_found = api_client.get(f"/api/v1/runs/{uuid4()}")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "NOT_FOUND"

    # Invalid UUID auth header returns 401
    bad_auth = api_client.get("/api/v1/tools", headers={"X-User-Id": "not-a-uuid"})
    assert bad_auth.status_code == 401
    assert bad_auth.json()["error"]["code"] == "UNAUTHORIZED"


def test_canonical_e2e_workflow_approval_path(
    api_client: TestClient, mock_providers: WorkspaceProviders
) -> None:
    # STEP 1-7: Submit canonical prompt as operator -> reads tracker, creates draft, pauses for calendar.create_event approval
    create_resp = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": CANONICAL_PROMPT},
    )
    assert create_resp.status_code == 201
    run_data = create_resp.json()
    run_id = run_data["id"]
    assert run_data["status"] == "WAITING_APPROVAL"

    # Verify read & draft steps succeeded, and NO calendar event was created yet
    step_tools = [s["tool_name"] for s in run_data["steps"] if s["tool_name"]]
    assert "sheets.list_spreadsheets" in step_tools
    assert "sheets.get_spreadsheet_rows" in step_tools
    assert "gmail.create_draft" in step_tools
    assert "calendar.create_event" in step_tools
    assert len(mock_providers.gmail.drafts) == 1
    assert "T-101" in str(mock_providers.gmail.drafts[0]["body"])
    assert "T-103" in str(mock_providers.gmail.drafts[0]["body"])
    assert len(mock_providers.calendar.events) == 3  # Only the 3 seeded events; none created yet

    assert len(run_data["pending_approvals"]) == 1
    approval = run_data["pending_approvals"][0]
    approval_id = approval["id"]
    assert approval["tool_name"] == "calendar.create_event"
    assert approval["status"] == "PENDING"

    # Operator CANNOT approve their own pending request (403)
    op_attempt = api_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"X-User-Role": "operator"},
        json={"decision": "APPROVE"},
    )
    assert op_attempt.status_code == 403

    # Inspect approval detail via GET /approvals/{id}
    inspect_resp = api_client.get(f"/api/v1/approvals/{approval_id}")
    assert inspect_resp.status_code == 200
    assert inspect_resp.json()["tool_name"] == "calendar.create_event"

    # STEP 8-11: Approver approves -> executes via mock provider -> marks CONSUMED -> final summary
    decision_resp = api_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"X-User-Role": "approver"},
        json={"decision": "APPROVE", "note": "Approved follow-up meeting."},
    )
    assert decision_resp.status_code == 200
    decided = decision_resp.json()
    assert decided["approval"]["status"] == "CONSUMED"
    assert decided["run_status"] == "COMPLETED"
    assert decided["executed_step"]["status"] == "SUCCEEDED"
    assert "T-101" in decided["final_summary"]
    assert "T-103" in decided["final_summary"]
    assert len(mock_providers.calendar.events) == 4  # New meeting created

    # Replay attempt on consumed approval returns 409 Conflict
    replay_resp = api_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"X-User-Role": "approver"},
        json={"decision": "APPROVE"},
    )
    assert replay_resp.status_code == 409

    # Verify audit logs captured the full lifecycle
    audit_resp = api_client.get(f"/api/v1/audit-logs?run_id={run_id}")
    assert audit_resp.status_code == 200
    event_types = {e["event_type"] for e in audit_resp.json()["items"]}
    assert {
        "TOOL_SUCCEEDED",
        "TOOL_BLOCKED_APPROVAL",
        "APPROVAL_CREATED",
        "APPROVAL_DECIDED",
    }.issubset(event_types)

    # Verify SSE event stream replays all workflow events
    sse_resp = api_client.get(f"/api/v1/runs/{run_id}/events")
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers["content-type"]
    sse_text = sse_resp.text
    for expected_evt in (
        "event: workflow.started",
        "event: plan.created",
        "event: tool.started",
        "event: tool.completed",
        "event: approval.required",
        "event: approval.decided",
        "event: workflow.completed",
    ):
        assert expected_evt in sse_text


def test_canonical_e2e_workflow_rejection_path(
    api_client: TestClient, mock_providers: WorkspaceProviders
) -> None:
    create_resp = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": CANONICAL_PROMPT},
    )
    assert create_resp.status_code == 201
    run_data = create_resp.json()
    approval_id = run_data["pending_approvals"][0]["id"]

    reject_resp = api_client.post(
        f"/api/v1/approvals/{approval_id}/decision",
        headers={"X-User-Role": "approver"},
        json={"decision": "REJECT", "note": "Team prefers async update instead of meeting."},
    )
    assert reject_resp.status_code == 200
    body = reject_resp.json()
    assert body["approval"]["status"] == "REJECTED"
    assert body["run_status"] == "COMPLETED"
    assert body["executed_step"]["status"] == "REJECTED"
    assert "rejected" in body["final_summary"].lower()
    # Confirm calendar event was NEVER created
    assert len(mock_providers.calendar.events) == 3


def test_run_cancellation_and_list_endpoints(api_client: TestClient) -> None:
    create_resp = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": CANONICAL_PROMPT},
    )
    assert create_resp.status_code == 201
    run_id = create_resp.json()["id"]
    approval_id = create_resp.json()["pending_approvals"][0]["id"]

    cancel_resp = api_client.post(
        f"/api/v1/runs/{run_id}/cancel",
        headers={"X-User-Role": "operator"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    # Pending approval was expired on cancel
    appr_resp = api_client.get(f"/api/v1/approvals/{approval_id}")
    assert appr_resp.status_code == 200
    assert appr_resp.json()["status"] == "EXPIRED"

    # Runs list & approvals list return paginated structures
    runs_list = api_client.get("/api/v1/runs?status=CANCELLED")
    assert runs_list.status_code == 200
    assert runs_list.json()["total"] >= 1

    approvals_list = api_client.get(f"/api/v1/approvals?run_id={run_id}")
    assert approvals_list.status_code == 200
    assert approvals_list.json()["total"] == 1


def test_multi_approval_sequential_email_send_and_calendar_event(
    api_client: TestClient, mock_providers: WorkspaceProviders
) -> None:
    prompt = (
        "Check my project tracker, identify delayed tasks, draft and send an email to the "
        "project manager explaining the delays, and schedule a follow-up meeting."
    )
    resp = api_client.post("/api/v1/runs", headers={"X-User-Role": "operator"}, json={"prompt": prompt})
    assert resp.status_code == 201
    run_data = resp.json()
    assert run_data["status"] == "WAITING_APPROVAL"
    assert run_data["pending_approvals"][0]["tool_name"] == "gmail.send_message"
    assert len(mock_providers.gmail.sent_messages) == 0
    assert len(mock_providers.calendar.events) == 3

    # Approve first sensitive action (gmail.send_message) -> pauses for second (calendar.create_event)
    first_id = run_data["pending_approvals"][0]["id"]
    dec1 = api_client.post(
        f"/api/v1/approvals/{first_id}/decision",
        headers={"X-User-Role": "approver"},
        json={"decision": "APPROVE"},
    )
    assert dec1.status_code == 200
    b1 = dec1.json()
    assert b1["approval"]["status"] == "CONSUMED"
    assert b1["run_status"] == "WAITING_APPROVAL"
    assert b1["pending_approvals"][0]["tool_name"] == "calendar.create_event"
    assert len(mock_providers.gmail.sent_messages) == 1
    assert len(mock_providers.calendar.events) == 3

    # Approve second sensitive action (calendar.create_event) -> completes workflow
    second_id = b1["pending_approvals"][0]["id"]
    dec2 = api_client.post(
        f"/api/v1/approvals/{second_id}/decision",
        headers={"X-User-Role": "approver"},
        json={"decision": "APPROVE"},
    )
    assert dec2.status_code == 200
    b2 = dec2.json()
    assert b2["approval"]["status"] == "CONSUMED"
    assert b2["run_status"] == "COMPLETED"
    assert len(mock_providers.calendar.events) == 4
    assert "T-101" in b2["final_summary"]


def test_reset_completed_history_preserves_active_failed_oauth_and_audit_logs(
    api_client: TestClient, test_settings: Any
) -> None:
    from sqlalchemy import select
    from app.db.models import AuditLog, OAuthConnection, User, WorkflowRun, WorkflowStep
    from app.db.session import build_engine, get_session_factory

    # 1. Create a COMPLETED read-only workflow run via API
    r_done = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": "List my recent emails."},
    )
    assert r_done.status_code == 201
    done_run_id = r_done.json()["id"]
    assert r_done.json()["status"] == "COMPLETED"

    # 2. Create a WAITING_APPROVAL workflow run via API
    r_wait = api_client.post(
        "/api/v1/runs",
        headers={"X-User-Role": "operator"},
        json={"prompt": CANONICAL_PROMPT},
    )
    assert r_wait.status_code == 201
    wait_run_id = r_wait.json()["id"]
    assert r_wait.json()["status"] == "WAITING_APPROVAL"

    # 3. Also seed FAILED, RUNNING runs and an OAuthConnection row directly in DB
    engine = build_engine(test_settings)
    db = get_session_factory(engine)()
    try:
        operator = db.scalar(select(User).where(User.role == "operator"))
        assert operator is not None

        failed_run = WorkflowRun(
            user_id=operator.id,
            user_prompt="Failed run should be preserved",
            status="FAILED",
            ai_provider="mock",
            integration_provider="mock",
            graph_state={},
        )
        running_run = WorkflowRun(
            user_id=operator.id,
            user_prompt="Active running workflow should be preserved",
            status="RUNNING",
            ai_provider="mock",
            integration_provider="mock",
            graph_state={},
        )
        oauth_conn = OAuthConnection(
            user_id=operator.id,
            provider="google",
            external_account_email="owner@example.com",
            status="CONNECTED",
            granted_scopes=["gmail.modify"],
        )
        db.add_all([failed_run, running_run, oauth_conn])
        db.commit()
        db.refresh(failed_run)
        db.refresh(running_run)
        failed_id = str(failed_run.id)
        running_id = str(running_run.id)
        audit_count_before = len(list(db.scalars(select(AuditLog)).all()))
    finally:
        db.close()

    # 4. Viewer role must be denied (403 Forbidden)
    forbidden = api_client.delete("/api/v1/runs/completed", headers={"X-User-Role": "viewer"})
    assert forbidden.status_code == 403

    # 5. Operator clears completed workflow history
    reset_resp = api_client.delete("/api/v1/runs/completed", headers={"X-User-Role": "operator"})
    assert reset_resp.status_code == 200
    assert reset_resp.json()["deleted_count"] == 1

    # 6. Verify COMPLETED run + its steps deleted; WAITING_APPROVAL, FAILED, RUNNING, OAuthConnection & AuditLogs preserved
    remaining = api_client.get("/api/v1/runs").json()
    remaining_ids = {item["id"] for item in remaining["items"]}
    assert done_run_id not in remaining_ids
    assert wait_run_id in remaining_ids
    assert failed_id in remaining_ids
    assert running_id in remaining_ids

    db = get_session_factory(engine)()
    try:
        from uuid import UUID

        done_steps = list(
            db.scalars(select(WorkflowStep).where(WorkflowStep.run_id == UUID(done_run_id))).all()
        )
        assert done_steps == []
        preserved_oauth = db.scalar(select(OAuthConnection).where(OAuthConnection.provider == "google"))
        assert preserved_oauth is not None
        assert preserved_oauth.status == "CONNECTED"

        audit_logs = list(db.scalars(select(AuditLog)).all())
        assert len(audit_logs) == audit_count_before + 1
        assert any(log.event_type == "WORKFLOW_HISTORY_RESET" for log in audit_logs)
    finally:
        db.close()
