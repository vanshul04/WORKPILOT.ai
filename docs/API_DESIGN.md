# API Design — WorkPilot AI

## 1. Conventions & Cross-Cutting Standards

- **Base Path**: `/api/v1`
- **Content Type**: `application/json` (and `text/event-stream` for workflow run updates)
- **Authentication / Context (Phase 1–2 -> Phase 5)**:
  - Local dev / demo mode accepts `X-User-Id` / `X-User-Role` context headers mapped to seeded RBAC users (replaced/backed by JWT/session auth in Phase 5).
- **Standard Error Envelope**:
  ```json
  {
    "error": {
      "code": "APPROVAL_REQUIRED",
      "message": "Tool 'gmail.send_message' requires human approval before execution.",
      "details": {
        "approval_id": "9f1e2c3d-4b5a-6789-0123-456789abcdef",
        "tool_name": "gmail.send_message"
      },
      "request_id": "req_01J..."
    }
  }
  ```
- **Pagination**: Cursor or `limit` (default `20`, max `100`) & `offset` with `{ "items": [...], "total": 42, "limit": 20, "offset": 0 }`.

---

## 2. Endpoint Summary

| Domain | Method & Path | Purpose | Min Role |
| :--- | :--- | :--- | :--- |
| **Health** | `GET /api/v1/health` | Service liveness, DB connectivity, active AI & integration modes | Public |
| **Runs** | `POST /api/v1/runs` | Create and start a new workflow run from natural-language prompt | `operator` |
| **Runs** | `GET /api/v1/runs` | List workflow runs with status filters | `viewer` |
| **Runs** | `GET /api/v1/runs/{run_id}` | Get run details, ordered steps, and pending approvals | `viewer` |
| **Runs** | `GET /api/v1/runs/{run_id}/events` | SSE stream of step transitions and approval requests | `viewer` |
| **Runs** | `POST /api/v1/runs/{run_id}/cancel` | Cancel an active or paused workflow run | `operator` |
| **Approvals** | `GET /api/v1/approvals` | List approval requests (filter by `status=PENDING`) | `viewer` |
| **Approvals** | `GET /api/v1/approvals/{approval_id}` | Inspect proposed arguments, rationale, hash, and expiry | `viewer` |
| **Approvals** | `POST /api/v1/approvals/{approval_id}/decision` | Approve or reject a pending sensitive action and resume run | `approver` |
| **Tools** | `GET /api/v1/tools` | List registered tools, JSON schemas, risk levels, and role access | `viewer` |
| **Audit** | `GET /api/v1/audit-logs` | Query immutable audit logs by run, tool, decision, or date range | `viewer` |
| **Integrations** | `GET /api/v1/integrations/status` | Inspect active provider modes (`mock` vs `google`) without exposing secrets | `viewer` |

---

## 3. Detailed Contract Specifications

### 3.1 Health Check
`GET /api/v1/health`

**Response `200 OK`:**
```json
{
  "status": "ok",
  "app_name": "WorkPilot AI",
  "environment": "development",
  "database": "connected",
  "ai_provider": "mock",
  "integrations_provider": "mock",
  "timestamp": "2026-12-10T18:15:00Z"
}
```

### 3.2 Create Workflow Run
`POST /api/v1/runs`

**Request Body:**
```json
{
  "prompt": "Check my project spreadsheet, identify delayed tasks, draft an email to the project manager, and schedule a follow-up meeting."
}
```
Validation rules:
- `prompt`: `string`, stripped, `min_length=3`, `max_length=4000`.

**Response `201 Created`:**
```json
{
  "id": "b6c4a8d0-1122-4333-8444-555566667777",
  "status": "WAITING_APPROVAL",
  "user_prompt": "Check my project spreadsheet, identify delayed tasks...",
  "ai_provider": "mock",
  "integration_provider": "mock",
  "steps": [
    {
      "id": "11111111-1111-1111-1111-111111111111",
      "step_index": 0,
      "step_type": "TOOL_CALL",
      "tool_name": "sheets.list_spreadsheets",
      "risk_level": "READ",
      "status": "SUCCEEDED"
    },
    {
      "id": "22222222-2222-2222-2222-222222222222",
      "step_index": 1,
      "step_type": "TOOL_CALL",
      "tool_name": "sheets.get_spreadsheet_rows",
      "risk_level": "READ",
      "status": "SUCCEEDED"
    },
    {
      "id": "33333333-3333-3333-3333-333333333333",
      "step_index": 2,
      "step_type": "TOOL_CALL",
      "tool_name": "gmail.create_draft",
      "risk_level": "DRAFT",
      "status": "SUCCEEDED"
    },
    {
      "id": "44444444-4444-4444-4444-444444444444",
      "step_index": 3,
      "step_type": "APPROVAL_WAIT",
      "tool_name": "gmail.send_message",
      "risk_level": "WRITE_SENSITIVE",
      "status": "WAITING_APPROVAL"
    }
  ],
  "pending_approvals": [
    {
      "id": "9f1e2c3d-4b5a-6789-0123-456789abcdef",
      "tool_name": "gmail.send_message",
      "risk_level": "WRITE_SENSITIVE",
      "status": "PENDING",
      "proposed_args": {
        "to": ["pm@company.example"],
        "subject": "Follow-up: Delayed Q4 Launch Tasks",
        "body": "Hi Elena, 2 tasks in the Q4 Launch Tracker are currently delayed..."
      },
      "expires_at": "2026-12-10T19:15:00Z"
    }
  ],
  "created_at": "2026-12-10T18:15:00Z"
}
```

### 3.3 Submit Approval Decision
`POST /api/v1/approvals/{approval_id}/decision`

**Request Body:**
```json
{
  "decision": "APPROVE",
  "note": "Verified recipient and task status; approved to send."
}
```
Validation rules:
- `decision`: `"APPROVE"` | `"REJECT"`
- `note`: optional `string`, `max_length=1000`

**Response `200 OK`:**
```json
{
  "approval": {
    "id": "9f1e2c3d-4b5a-6789-0123-456789abcdef",
    "status": "CONSUMED",
    "decided_at": "2026-12-10T18:16:10Z",
    "consumed_at": "2026-12-10T18:16:11Z"
  },
  "run_status": "WAITING_APPROVAL",
  "executed_step": {
    "tool_name": "gmail.send_message",
    "status": "SUCCEEDED",
    "sanitized_output": {
      "message_id": "mock-msg-1042",
      "status": "SENT"
    }
  }
}
```

**Conflict / Error Cases:**
- `403 Forbidden`: User role (`viewer` or `operator` without approver privilege) cannot approve.
- `409 Conflict`: Approval is already `APPROVED`, `REJECTED`, `CONSUMED`, or `EXPIRED`.
- `422 Unprocessable Entity`: Invalid payload or schema mismatch.

### 3.4 List Registered Tools
`GET /api/v1/tools`

**Response `200 OK`:**
```json
{
  "items": [
    {
      "name": "sheets.get_spreadsheet_rows",
      "provider": "sheets",
      "description": "Read rows from a spreadsheet range.",
      "risk_level": "READ",
      "requires_approval": false,
      "allowed_roles": ["viewer", "operator", "approver", "admin"],
      "input_schema": { "type": "object", "properties": { "spreadsheet_id": { "type": "string" } } }
    },
    {
      "name": "gmail.send_message",
      "provider": "gmail",
      "description": "Send an email message to external or internal recipients.",
      "risk_level": "WRITE_SENSITIVE",
      "requires_approval": true,
      "allowed_roles": ["operator", "approver", "admin"],
      "input_schema": { "type": "object", "properties": { "to": { "type": "array" }, "subject": { "type": "string" }, "body": { "type": "string" } } }
    }
  ]
}
```

### 3.5 Query Audit Logs
`GET /api/v1/audit-logs?run_id=...&event_type=...&decision=...&tool_name=...&limit=50&offset=0`

Returns chronological immutable records showing actor, role, tool name, risk level, policy decision, sanitized arguments/outputs, and execution duration.

### 3.6 Workflow Event Stream (SSE)
`GET /api/v1/runs/{run_id}/events?follow=true`

Streams `text/event-stream` events replaying persisted state transitions and live updates:
- `workflow.started`
- `plan.created`
- `tool.started`
- `tool.completed`
- `approval.required`
- `approval.decided`
- `workflow.completed`
- `workflow.failed`

All event payloads pass through `sanitize_payload()` so secrets and credentials are never emitted.

### 3.7 Authentication, OAuth 2.0 & Dashboard Endpoints
- `GET /api/v1/auth/session`: Returns authentication status, active user profile, CSRF token, and configured login mechanisms (`google_oauth_configured`, `password_login_configured`, `local_dev_auth_enabled`).
- `POST /api/v1/auth/login`: Authenticates the workspace owner (`OWNER_EMAIL` + `OWNER_PASSWORD` or stored bcrypt hash) and sets an HttpOnly session cookie + CSRF token.
- `POST /api/v1/auth/logout`: Revokes the active server-side session and clears the session cookie.
- `GET /api/v1/auth/google/start`: Starts Google OAuth 2.0 Sign-In + Workspace connection (`purpose=login`).
- `GET /api/v1/integrations/google/start`: Initiates authenticated PKCE OAuth authorization URL (`purpose=connect`).
- `GET /api/v1/integrations/google/callback`: Validates OAuth `state`, exchanges `code` + PKCE `code_verifier`, encrypts tokens via `TOKEN_ENCRYPTION_KEY`, and establishes session when `purpose=login`.
- `POST /api/v1/integrations/google/disconnect`: Revokes tokens upstream (best effort) and clears encrypted credentials from DB.
- `GET /api/v1/dashboard/summary`: Returns zero-fake-data SQL-computed KPI totals, daily trend, approval distribution, and tool usage distribution.
