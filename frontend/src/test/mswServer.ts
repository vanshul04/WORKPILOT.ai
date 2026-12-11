import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type {
  ApprovalDetailResponse,
  AuditLogEntry,
  ToolMetadata,
  WorkflowRunResponse
} from "../types/api";

export const MOCK_TOOLS: ToolMetadata[] = [
  {
    name: "sheets.list_spreadsheets",
    provider: "sheets",
    description: "List available spreadsheets in the workspace.",
    risk_level: "READ",
    requires_approval: false,
    allowed_roles: ["viewer", "operator", "approver", "admin"],
    input_schema: { type: "object", properties: {} }
  },
  {
    name: "sheets.get_spreadsheet_rows",
    provider: "sheets",
    description: "Read headers and cell rows from a spreadsheet range.",
    risk_level: "READ",
    requires_approval: false,
    allowed_roles: ["viewer", "operator", "approver", "admin"],
    input_schema: {
      type: "object",
      properties: { spreadsheet_id: { type: "string" } }
    }
  },
  {
    name: "sheets.update_cells",
    provider: "sheets",
    description: "Update cell values in a spreadsheet range.",
    risk_level: "WRITE_SENSITIVE",
    requires_approval: true,
    allowed_roles: ["operator", "approver", "admin"],
    input_schema: {
      type: "object",
      properties: { spreadsheet_id: { type: "string" }, range_name: { type: "string" } }
    }
  },
  {
    name: "gmail.list_messages",
    provider: "gmail",
    description: "Search or list recent email messages in Gmail.",
    risk_level: "READ",
    requires_approval: false,
    allowed_roles: ["viewer", "operator", "approver", "admin"],
    input_schema: { type: "object", properties: { query: { type: "string" } } }
  },
  {
    name: "gmail.get_message",
    provider: "gmail",
    description: "Retrieve full content of a specific Gmail message by ID.",
    risk_level: "READ",
    requires_approval: false,
    allowed_roles: ["viewer", "operator", "approver", "admin"],
    input_schema: { type: "object", properties: { message_id: { type: "string" } } }
  },
  {
    name: "gmail.create_draft",
    provider: "gmail",
    description: "Create an unsent email draft in Gmail.",
    risk_level: "DRAFT",
    requires_approval: false,
    allowed_roles: ["operator", "approver", "admin"],
    input_schema: { type: "object", properties: { subject: { type: "string" } } }
  },
  {
    name: "gmail.send_message",
    provider: "gmail",
    description: "Send an email message to recipients.",
    risk_level: "WRITE_SENSITIVE",
    requires_approval: true,
    allowed_roles: ["operator", "approver", "admin"],
    input_schema: { type: "object", properties: { to: { type: "array" } } }
  },
  {
    name: "calendar.list_events",
    provider: "calendar",
    description: "List upcoming calendar events within a time window.",
    risk_level: "READ",
    requires_approval: false,
    allowed_roles: ["viewer", "operator", "approver", "admin"],
    input_schema: { type: "object", properties: { start_iso: { type: "string" } } }
  },
  {
    name: "calendar.create_event",
    provider: "calendar",
    description: "Create a calendar meeting event and invite attendees.",
    risk_level: "WRITE_SENSITIVE",
    requires_approval: true,
    allowed_roles: ["operator", "approver", "admin"],
    input_schema: { type: "object", properties: { title: { type: "string" } } }
  }
];

interface MockState {
  runs: WorkflowRunResponse[];
  approvals: ApprovalDetailResponse[];
  auditLogs: AuditLogEntry[];
}

function createInitialState(): MockState {
  const runId = "11111111-1111-4111-8111-111111111111";
  const stepId = "22222222-2222-4222-8222-222222222222";
  const approvalId = "33333333-3333-4333-8333-333333333333";
  const now = "2026-12-10T18:00:00Z";
  const future = "2027-12-10T18:00:00Z";

  return {
    runs: [
      {
        id: runId,
        user_id: "00000000-0000-4000-8000-000000000002",
        status: "WAITING_APPROVAL",
        user_prompt:
          "Check my project tracker, identify delayed tasks, draft an email to the project manager explaining the delays, and schedule a follow-up meeting.",
        ai_provider: "mock",
        integration_provider: "mock",
        final_summary: null,
        error_message: null,
        steps: [
          {
            id: "s-0",
            step_index: 0,
            step_type: "PLAN",
            tool_name: null,
            risk_level: null,
            status: "SUCCEEDED",
            tool_args: null,
            sanitized_output: {
              goal: "Check tracker and propose follow-up",
              steps: [{ step_description: "Read project tracker", tool_name: "sheets.get_spreadsheet_rows" }]
            },
            error_message: null,
            started_at: now,
            finished_at: now
          },
          {
            id: "s-1",
            step_index: 1,
            step_type: "TOOL_CALL",
            tool_name: "sheets.get_spreadsheet_rows",
            risk_level: "READ",
            status: "SUCCEEDED",
            tool_args: { spreadsheet_id: "sheet-q4-launch", range_name: "Tasks!A1:F50" },
            sanitized_output: {
              rows: [
                ["T-101", "Finalize OAuth Threat Model", "Marcus Lee", "2026-12-08", "DELAYED", "Waiting"],
                ["T-103", "Customer Onboarding Runbook", "Elena Vance", "2026-12-07", "DELAYED", "Blocked"]
              ]
            },
            error_message: null,
            started_at: now,
            finished_at: now
          },
          {
            id: "s-2",
            step_index: 2,
            step_type: "TOOL_CALL",
            tool_name: "gmail.create_draft",
            risk_level: "DRAFT",
            status: "SUCCEEDED",
            tool_args: {
              to: ["elena.vance@workpilot.example"],
              subject: "Follow-up: 2 Delayed Tasks in Q4 Launch Tracker",
              body: "T-101 and T-103 are delayed."
            },
            sanitized_output: { draft_id: "mock-draft-0001", status: "DRAFT_CREATED" },
            error_message: null,
            started_at: now,
            finished_at: now
          },
          {
            id: stepId,
            step_index: 3,
            step_type: "APPROVAL_WAIT",
            tool_name: "calendar.create_event",
            risk_level: "WRITE_SENSITIVE",
            status: "WAITING_APPROVAL",
            tool_args: {
              title: "Q4 Launch Delayed Tasks Follow-up",
              start_iso: "2026-12-11T15:00:00Z",
              end_iso: "2026-12-11T15:30:00Z",
              attendees: ["elena.vance@workpilot.example"]
            },
            sanitized_output: null,
            error_message: null,
            started_at: now,
            finished_at: null
          }
        ],
        pending_approvals: [
          {
            id: approvalId,
            tool_name: "calendar.create_event",
            risk_level: "WRITE_SENSITIVE",
            status: "PENDING",
            proposed_args: {
              title: "Q4 Launch Delayed Tasks Follow-up",
              start_iso: "2026-12-11T05:30:00Z",
              end_iso: "2026-12-11T06:00:00Z",
              timezone: "Asia/Kolkata",
              local_start_iso: "2026-12-11T11:00:00+05:30",
              local_end_iso: "2026-12-11T11:30:00+05:30",
              attendees: ["elena.vance@workpilot.example"]
            },
            args_hash: "a".repeat(64),
            rationale: "Schedule follow-up sync with project manager Elena Vance.",
            expires_at: future
          }
        ],
        created_at: now,
        updated_at: now,
        completed_at: null
      },
      {
        id: "77777777-7777-4777-8777-777777777777",
        user_id: "00000000-0000-4000-8000-000000000002",
        status: "COMPLETED",
        user_prompt: "List my recent emails and summarize their subjects and important action items.",
        ai_provider: "mock",
        integration_provider: "mock",
        final_summary: "Summarized 3 email(s) and action items: Q4 Launch Weekly Check-in.",
        error_message: null,
        steps: [
          {
            id: "r2-s0",
            step_index: 0,
            step_type: "TOOL_CALL",
            tool_name: "gmail.list_messages",
            risk_level: "READ",
            status: "SUCCEEDED",
            tool_args: { query: "", max_results: 10 },
            sanitized_output: { messages: [{ message_id: "mock-msg-001" }] },
            error_message: null,
            started_at: "2026-12-10T17:00:00Z",
            finished_at: "2026-12-10T17:00:01Z"
          }
        ],
        pending_approvals: [],
        created_at: "2026-12-10T17:00:00Z",
        updated_at: "2026-12-10T17:00:01Z",
        completed_at: "2026-12-10T17:00:01Z"
      }
    ],
    approvals: [
      {
        id: approvalId,
        run_id: runId,
        step_id: stepId,
        requested_by_user_id: "00000000-0000-4000-8000-000000000002",
        reviewed_by_user_id: null,
        tool_name: "calendar.create_event",
        risk_level: "WRITE_SENSITIVE",
        status: "PENDING",
        proposed_args: {
          title: "Q4 Launch Delayed Tasks Follow-up",
          start_iso: "2026-12-11T05:30:00Z",
          end_iso: "2026-12-11T06:00:00Z",
          timezone: "Asia/Kolkata",
          local_start_iso: "2026-12-11T11:00:00+05:30",
          local_end_iso: "2026-12-11T11:30:00+05:30",
          attendees: ["elena.vance@workpilot.example"]
        },
        args_hash: "a".repeat(64),
        rationale: "Schedule follow-up sync with project manager Elena Vance.",
        decision_note: null,
        expires_at: future,
        decided_at: null,
        consumed_at: null,
        created_at: now
      }
    ],
    auditLogs: [
      {
        id: "audit-1",
        run_id: runId,
        step_id: "s-1",
        approval_id: null,
        actor_user_id: "00000000-0000-4000-8000-000000000002",
        actor_role: "operator",
        event_type: "TOOL_SUCCEEDED",
        tool_name: "sheets.get_spreadsheet_rows",
        risk_level: "READ",
        decision: "ALLOW",
        sanitized_input: { spreadsheet_id: "sheet-q4-launch" },
        sanitized_output: { rows_count: 5 },
        duration_ms: 4,
        error_code: null,
        created_at: now
      },
      {
        id: "audit-2",
        run_id: runId,
        step_id: stepId,
        approval_id: approvalId,
        actor_user_id: "00000000-0000-4000-8000-000000000002",
        actor_role: "operator",
        event_type: "TOOL_BLOCKED_APPROVAL",
        tool_name: "calendar.create_event",
        risk_level: "WRITE_SENSITIVE",
        decision: "REQUIRE_APPROVAL",
        sanitized_input: { title: "Q4 Launch Delayed Tasks Follow-up" },
        sanitized_output: null,
        duration_ms: 2,
        error_code: "APPROVAL_REQUIRED",
        created_at: now
      }
    ]
  };
}

let state = createInitialState();

export function resetMockApiState(): void {
  state = createInitialState();
}

export const handlers = [
  http.get("*/api/v1/health", () =>
    HttpResponse.json({
      status: "ok",
      app_name: "WorkPilot AI",
      environment: "development",
      database: "connected",
      ai_provider: "mock",
      integrations_provider: "mock",
      timestamp: "2026-12-10T18:00:00Z"
    })
  ),

  http.get("*/api/v1/auth/session", ({ request }) => {
    const role = (request.headers.get("X-User-Role") || "operator").toLowerCase();
    const usersByRole: Record<string, { id: string; email: string; full_name: string }> = {
      viewer: {
        id: "00000000-0000-4000-8000-000000000001",
        email: "viewer@workpilot.local",
        full_name: "Local Viewer"
      },
      operator: {
        id: "00000000-0000-4000-8000-000000000002",
        email: "operator@workpilot.local",
        full_name: "Alex Chen (Operator)"
      },
      approver: {
        id: "00000000-0000-4000-8000-000000000003",
        email: "approver@workpilot.local",
        full_name: "Elena Vance (Approver)"
      },
      admin: {
        id: "00000000-0000-4000-8000-000000000004",
        email: "admin@workpilot.local",
        full_name: "WorkPilot Admin"
      }
    };
    const u = usersByRole[role] ?? usersByRole.operator;
    return HttpResponse.json({
      authenticated: true,
      environment: "development",
      local_dev_auth_enabled: true,
      google_oauth_configured: false,
      password_login_configured: false,
      csrf_token: "test-csrf-token",
      user: {
        id: u.id,
        email: u.email,
        full_name: u.full_name,
        role,
        auth_mode: "local_dev_header"
      }
    });
  }),

  http.get("*/api/v1/dashboard/summary", () =>
    HttpResponse.json({
      total_runs: state.runs.length,
      completed_runs: state.runs.filter((r) => r.status === "COMPLETED").length,
      waiting_approval_runs: state.runs.filter((r) => r.status === "WAITING_APPROVAL").length,
      failed_or_cancelled_runs: state.runs.filter(
        (r) => r.status === "FAILED" || r.status === "CANCELLED"
      ).length,
      pending_approvals: state.approvals.filter((a) => a.status === "PENDING").length,
      registered_tools: MOCK_TOOLS.length,
      trend: state.runs.length
        ? [{ label: "Dec 10", total: state.runs.length, completed: 1, failed: 0 }]
        : [],
      approval_distribution: state.approvals.length
        ? [{ label: "PENDING", count: state.approvals.length }]
        : [],
      tool_distribution: state.runs.length
        ? [{ label: "sheets.get_spreadsheet_rows", count: 1 }]
        : []
    })
  ),

  http.get("*/api/v1/integrations/status", ({ request }) =>
    HttpResponse.json({
      ai_provider: "mock",
      configured_ai_provider: "mock",
      gemini_configured: true,
      gemini_model: "gemini-2.5-flash",
      last_gemini_inference_at: null,
      integrations_provider: "mock",
      oauth_configured: false,
      token_encryption_configured: false,
      account_email: null,
      granted_scopes: [],
      token_expires_at: null,
      auth_mode: request.headers.get("X-User-Role") ? "local_dev_header" : "local_dev_header",
      environment: "development",
      providers: {
        sheets: { mode: "mock", status: "CONNECTED", credentials_required: false },
        gmail: { mode: "mock", status: "CONNECTED", credentials_required: false },
        calendar: { mode: "mock", status: "CONNECTED", credentials_required: false }
      }
    })
  ),

  http.get("*/api/v1/tools", () =>
    HttpResponse.json({ items: MOCK_TOOLS })
  ),

  http.get("*/api/v1/runs", ({ request }) => {
    const url = new URL(request.url);
    const statusParam = url.searchParams.get("status");
    const items = statusParam
      ? state.runs.filter((r) => r.status === statusParam)
      : state.runs;
    return HttpResponse.json({
      items,
      total: items.length,
      limit: 100,
      offset: 0
    });
  }),

  http.delete("*/api/v1/runs/completed", ({ request }) => {
    const role = request.headers.get("X-User-Role") ?? "operator";
    if (role === "viewer") {
      return HttpResponse.json(
        { error: { code: "FORBIDDEN", message: "Forbidden" } },
        { status: 403 }
      );
    }
    const before = state.runs.length;
    state.runs = state.runs.filter((r) => r.status !== "COMPLETED");
    const deletedCount = before - state.runs.length;
    return HttpResponse.json({
      deleted_count: deletedCount,
      message: `Cleared ${deletedCount} completed workflow run(s) from history.`
    });
  }),

  http.post("*/api/v1/runs", async ({ request }) => {
    const role = request.headers.get("X-User-Role") ?? "operator";
    if (role === "viewer") {
      return HttpResponse.json(
        {
          error: {
            code: "FORBIDDEN",
            message: "Role 'viewer' is not authorized for this operation."
          }
        },
        { status: 403 }
      );
    }
    const body = (await request.json()) as { prompt: string };
    const newRunId = "44444444-4444-4444-8444-444444444444";
    const newApprId = "55555555-5555-4555-8555-555555555555";
    const newStepId = "66666666-6666-4666-8666-666666666666";
    const now = new Date().toISOString();
    const future = new Date(Date.now() + 3600_000).toISOString();

    const created: WorkflowRunResponse = {
      ...state.runs[0],
      id: newRunId,
      user_prompt: body.prompt,
      created_at: now,
      updated_at: now,
      pending_approvals: [
        {
          ...state.runs[0].pending_approvals[0],
          id: newApprId,
          expires_at: future
        }
      ]
    };
    state.runs = [created, ...state.runs];
    state.approvals = [
      {
        ...state.approvals[0],
        id: newApprId,
        run_id: newRunId,
        step_id: newStepId,
        expires_at: future,
        created_at: now
      },
      ...state.approvals
    ];
    return HttpResponse.json(created, { status: 201 });
  }),

  http.get("*/api/v1/runs/:runId", ({ params }) => {
    const run = state.runs.find((r) => r.id === params.runId);
    if (!run) {
      return HttpResponse.json(
        { error: { code: "NOT_FOUND", message: "Workflow run not found." } },
        { status: 404 }
      );
    }
    return HttpResponse.json(run);
  }),

  http.get("*/api/v1/runs/:runId/events", ({ params }) => {
    const runId = String(params.runId);
    const streamBody =
      `event: workflow.started\ndata: ${JSON.stringify({
        event: "workflow.started",
        run_id: runId,
        timestamp: "2026-12-10T18:00:01Z",
        data: { ai_provider: "mock" }
      })}\n\n` +
      `event: plan.created\ndata: ${JSON.stringify({
        event: "plan.created",
        run_id: runId,
        timestamp: "2026-12-10T18:00:02Z",
        data: { step_count: 4 }
      })}\n\n` +
      `event: approval.required\ndata: ${JSON.stringify({
        event: "approval.required",
        run_id: runId,
        timestamp: "2026-12-10T18:00:03Z",
        data: { tool_name: "calendar.create_event" }
      })}\n\n`;

    return new HttpResponse(streamBody, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" }
    });
  }),

  http.post("*/api/v1/runs/:runId/cancel", ({ params }) => {
    const run = state.runs.find((r) => r.id === params.runId);
    if (!run) {
      return HttpResponse.json(
        { error: { code: "NOT_FOUND", message: "Run not found" } },
        { status: 404 }
      );
    }
    run.status = "CANCELLED";
    run.pending_approvals = [];
    return HttpResponse.json(run);
  }),

  http.get("*/api/v1/approvals", ({ request }) => {
    const url = new URL(request.url);
    const statusParam = url.searchParams.get("status");
    const items = statusParam
      ? state.approvals.filter((a) => a.status === statusParam)
      : state.approvals;
    return HttpResponse.json({
      items,
      total: items.length,
      limit: 100,
      offset: 0
    });
  }),

  http.get("*/api/v1/approvals/:approvalId", ({ params }) => {
    const appr = state.approvals.find((a) => a.id === params.approvalId);
    if (!appr) {
      return HttpResponse.json(
        { error: { code: "NOT_FOUND", message: "Approval not found" } },
        { status: 404 }
      );
    }
    return HttpResponse.json(appr);
  }),

  http.post("*/api/v1/approvals/:approvalId/decision", async ({ params, request }) => {
    const role = request.headers.get("X-User-Role") ?? "operator";
    if (role !== "approver" && role !== "admin") {
      return HttpResponse.json(
        {
          error: {
            code: "FORBIDDEN",
            message: `Role '${role}' is not authorized for this operation.`
          }
        },
        { status: 403 }
      );
    }

    const appr = state.approvals.find((a) => a.id === params.approvalId);
    if (!appr) {
      return HttpResponse.json(
        { error: { code: "NOT_FOUND", message: "Approval not found" } },
        { status: 404 }
      );
    }
    if (appr.status !== "PENDING") {
      return HttpResponse.json(
        {
          error: {
            code: "CONFLICT",
            message: `Approval request is already '${appr.status}'.`
          }
        },
        { status: 409 }
      );
    }

    const body = (await request.json()) as { decision: "APPROVE" | "REJECT"; note?: string };
    const now = new Date().toISOString();
    appr.status = body.decision === "APPROVE" ? "CONSUMED" : "REJECTED";
    appr.decided_at = now;
    appr.consumed_at = body.decision === "APPROVE" ? now : null;
    appr.decision_note = body.note ?? null;

    const run = state.runs.find((r) => r.id === appr.run_id);
    if (run) {
      run.status = "COMPLETED";
      run.pending_approvals = [];
      run.final_summary =
        body.decision === "APPROVE"
          ? "Identified 2 delayed task(s): T-101, T-103. Scheduled meeting 'Q4 Launch Delayed Tasks Follow-up'."
          : "Action 'calendar.create_event' was rejected by the reviewer and was NOT executed.";
    }

    state.auditLogs.unshift({
      id: `audit-${Date.now()}`,
      run_id: appr.run_id,
      step_id: appr.step_id,
      approval_id: appr.id,
      actor_user_id: "00000000-0000-4000-8000-000000000003",
      actor_role: role,
      event_type: "APPROVAL_DECIDED",
      tool_name: appr.tool_name,
      risk_level: "WRITE_SENSITIVE",
      decision: body.decision === "APPROVE" ? "ALLOW" : "DENY",
      sanitized_input: appr.proposed_args,
      sanitized_output: { decision: body.decision, status: appr.status },
      duration_ms: 8,
      error_code: null,
      created_at: now
    });

    return HttpResponse.json({
      approval: {
        id: appr.id,
        status: appr.status,
        decided_at: appr.decided_at,
        consumed_at: appr.consumed_at
      },
      run_status: "COMPLETED",
      final_summary: run?.final_summary ?? null,
      executed_step: {
        tool_name: appr.tool_name,
        status: body.decision === "APPROVE" ? "SUCCEEDED" : "REJECTED",
        sanitized_output:
          body.decision === "APPROVE" ? { event_id: "mock-evt-004" } : null,
        error_message: null
      },
      pending_approvals: []
    });
  }),

  http.get("*/api/v1/audit-logs", ({ request }) => {
    const url = new URL(request.url);
    const decision = url.searchParams.get("decision");
    const toolName = url.searchParams.get("tool_name");
    const eventType = url.searchParams.get("event_type");

    let items = [...state.auditLogs];
    if (decision) items = items.filter((i) => i.decision === decision);
    if (toolName) items = items.filter((i) => i.tool_name === toolName);
    if (eventType) items = items.filter((i) => i.event_type === eventType);

    return HttpResponse.json({
      items,
      total: items.length,
      limit: 20,
      offset: 0
    });
  })
];

export const server = setupServer(...handlers);
