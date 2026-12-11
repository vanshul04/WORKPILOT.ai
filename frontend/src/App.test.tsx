import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "./App";
import { parseSSEFrame } from "./services/sseClient";
import { server } from "./test/mswServer";

function renderApp(initialPath = "/") {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <AppRoutes />
    </MemoryRouter>
  );
}

describe("WorkPilot AI Frontend Control Plane", () => {
  it("renders dashboard KPIs, analytics, and mock integration status from backend APIs", async () => {
    renderApp("/");

    expect(await screen.findByText("Control Plane Overview")).toBeInTheDocument();
    expect(screen.getByText("Total Workflow Runs")).toBeInTheDocument();
    expect(screen.getByText("Registered Tools")).toBeInTheDocument();
    expect(screen.getByText("Execution Count Over Time")).toBeInTheDocument();
    expect(screen.getByText("Workflow Success Rate")).toBeInTheDocument();
    expect(screen.getByText("Approval Status Distribution")).toBeInTheDocument();
    expect(screen.getByText("Tool Usage Distribution")).toBeInTheDocument();
    expect(screen.getByText("MODE: MOCK")).toBeInTheDocument();
  });

  it("navigates across all primary sections", async () => {
    const user = userEvent.setup();
    renderApp("/");

    await screen.findByText("Control Plane Overview");
    const nav = screen.getByRole("navigation", { name: /Main navigation/i });

    await user.click(within(nav).getByRole("link", { name: /^AI Workspace$/i }));
    expect(await screen.findByLabelText(/Natural-Language Workspace Command/i)).toBeInTheDocument();

    await user.click(within(nav).getByRole("link", { name: /^Workflow Runs$/i }));
    expect(await screen.findByLabelText(/Search workflow ID or prompt/i)).toBeInTheDocument();

    await user.click(within(nav).getByRole("link", { name: /^Approvals/i }));
    expect(await screen.findByText("Approval Center")).toBeInTheDocument();

    await user.click(within(nav).getByRole("link", { name: /^Tools & Integrations$/i }));
    expect(await screen.findByText("Tools Catalog & Integrations")).toBeInTheDocument();

    await user.click(within(nav).getByRole("link", { name: /^Audit Logs$/i }));
    expect(await screen.findByText("Read-Only Immutable Trail")).toBeInTheDocument();

    await user.click(within(nav).getByRole("link", { name: /^Settings$/i }));
    expect(await screen.findByText("Application & Environment Settings")).toBeInTheDocument();
  });

  it("submits workflow in AI Workspace, streams SSE events, and surfaces pending approval", async () => {
    const user = userEvent.setup();
    renderApp("/workspace");

    const input = await screen.findByLabelText(/Natural-Language Workspace Command/i);
    await user.type(
      input,
      "Check my project tracker, identify delayed tasks, draft an email, and schedule a follow-up meeting."
    );
    await user.click(screen.getByRole("button", { name: /Run Workflow/i }));

    expect(await screen.findByText(/Human Approval Required Before Execution/i)).toBeInTheDocument();
    expect(await screen.findByText("workflow.started")).toBeInTheDocument();
    expect(screen.getByText("plan.created")).toBeInTheDocument();
    expect(screen.getByText("approval.required")).toBeInTheDocument();
    expect(screen.getAllByText(/T-101/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/T-103/).length).toBeGreaterThanOrEqual(1);
  });

  it("blocks unauthorized operator approval (403) and succeeds after switching to approver", async () => {
    const user = userEvent.setup();
    renderApp("/approvals");

    const reviewBtn = await screen.findByRole("button", { name: /Review & Decide/i });
    await user.click(reviewBtn);

    expect(await screen.findByText(/SHA-256 Argument Integrity Hash/i)).toBeInTheDocument();

    // Operator attempts to approve -> backend returns 403 Forbidden
    await user.click(screen.getByRole("button", { name: /Approve & Execute/i }));
    await user.click(screen.getByRole("button", { name: /Confirm APPROVE/i }));
    expect(await screen.findByText(/Forbidden \(403\)/i)).toBeInTheDocument();

    // Close modal, switch dev role to approver, and approve
    await user.click(screen.getByRole("button", { name: /Close approval modal/i }));
    await user.selectOptions(
      await screen.findByLabelText("Development Role Switcher"),
      "approver"
    );

    await user.click(screen.getByRole("button", { name: /Review & Decide/i }));
    await user.click(screen.getByRole("button", { name: /Approve & Execute/i }));
    await user.click(screen.getByRole("button", { name: /Confirm APPROVE/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(await screen.findByText(/Approved \/ Executed \(1\)/i)).toBeInTheDocument();
  });

  it("handles approval rejection cleanly without executing action", async () => {
    const user = userEvent.setup();
    renderApp("/approvals");

    await user.selectOptions(
      await screen.findByLabelText("Development Role Switcher"),
      "approver"
    );
    await user.click(await screen.findByRole("button", { name: /Review & Decide/i }));
    await user.click(screen.getByRole("button", { name: /^Reject$/i }));
    await user.click(screen.getByRole("button", { name: /Confirm REJECT/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(await screen.findByText(/Rejected \(1\)/i)).toBeInTheDocument();
  });

  it("displays all 9 registered tools grouped by provider and mock integrations", async () => {
    renderApp("/tools");

    expect(await screen.findByText("Google Sheets")).toBeInTheDocument();
    expect(screen.getByText("Gmail")).toBeInTheDocument();
    expect(screen.getByText("Google Calendar")).toBeInTheDocument();

    for (const toolName of [
      "sheets.list_spreadsheets",
      "sheets.get_spreadsheet_rows",
      "sheets.update_cells",
      "gmail.list_messages",
      "gmail.get_message",
      "gmail.create_draft",
      "gmail.send_message",
      "calendar.list_events",
      "calendar.create_event"
    ]) {
      expect(screen.getByText(toolName)).toBeInTheDocument();
    }
    expect(screen.getAllByText("MOCK").length).toBeGreaterThanOrEqual(3);
  });

  it("filters read-only audit logs and opens detailed inspection modal", async () => {
    const user = userEvent.setup();
    renderApp("/audit");

    const table = await screen.findByRole("table");
    expect(within(table).getByText("TOOL_BLOCKED_APPROVAL")).toBeInTheDocument();
    await user.selectOptions(
      screen.getByLabelText("Filter by policy decision"),
      "REQUIRE_APPROVAL"
    );

    await waitFor(() => {
      const updatedTable = screen.getByRole("table");
      expect(within(updatedTable).queryByText("TOOL_SUCCEEDED")).not.toBeInTheDocument();
    });
    expect(within(screen.getByRole("table")).getByText("TOOL_BLOCKED_APPROVAL")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Details" }));
    expect(await screen.findByText("Sanitized Input")).toBeInTheDocument();
  });

  it("renders actionable error banner with retry on backend API failure", async () => {
    server.use(
      http.get("*/api/v1/tools", () =>
        HttpResponse.json(
          {
            error: {
              code: "INTERNAL_SERVER_ERROR",
              message: "Simulated backend outage"
            }
          },
          { status: 500 }
        )
      )
    );

    renderApp("/tools");
    expect(await screen.findByText("Unable to load tools & integrations")).toBeInTheDocument();
    expect(screen.getByText("Simulated backend outage")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/i })).toBeInTheDocument();
  });

  it("supports RBAC role switching in Settings", async () => {
    const user = userEvent.setup();
    renderApp("/settings");

    expect(await screen.findByText("Development-Only RBAC Role Switcher")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /WorkPilot Admin/i }));
    expect(screen.getByText("admin@workpilot.local")).toBeInTheDocument();
  });

  it("cancels an eligible workflow run with confirmation in Workflow Runs", async () => {
    const user = userEvent.setup();
    renderApp("/runs");

    expect(await screen.findByText(/Execution Steps/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Cancel Workflow/i }));
    expect(await screen.findByText(/Cancel Workflow Run\?/i)).toBeInTheDocument();

    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Cancel Workflow/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.getAllByText("CANCELLED").length).toBeGreaterThanOrEqual(1);
  });

  it("parses valid SSE frames and ignores malformed or comment frames", () => {
    expect(parseSSEFrame(": keep-alive")).toBeNull();
    expect(parseSSEFrame("event: bad\ndata: {not-json")).toBeNull();

    const parsed = parseSSEFrame(
      'event: tool.completed\ndata: {"event":"tool.completed","run_id":"r1","timestamp":"2026-12-10T18:00:00Z","data":{"tool_name":"gmail.create_draft"}}'
    );
    expect(parsed).not.toBeNull();
    expect(parsed?.event).toBe("tool.completed");
    expect(parsed?.data.tool_name).toBe("gmail.create_draft");
  });

  it("switches cleanly between multiple workflow runs without stale details and shows timezone in approvals", async () => {
    const user = userEvent.setup();
    renderApp("/runs");

    const detailsPane = await screen.findByLabelText("Selected workflow details");
    expect(await within(detailsPane).findByText(/11111111-1111-4111-8111-111111111111/)).toBeInTheDocument();
    expect(within(detailsPane).getByText(/Pending Approvals \(1\)/)).toBeInTheDocument();

    // Switch to second workflow run
    const runsList = screen.getByLabelText("Workflow runs list");
    await user.click(
      within(runsList).getByRole("button", { name: /List my recent emails/i })
    );

    await waitFor(() => {
      expect(within(detailsPane).getByText(/77777777-7777-4777-8777-777777777777/)).toBeInTheDocument();
    });
    expect(within(detailsPane).getByText(/Summarized 3 email\(s\)/)).toBeInTheDocument();
    expect(within(detailsPane).getByText("gmail.list_messages")).toBeInTheDocument();
    expect(within(detailsPane).queryByText(/11111111-1111-4111-8111-111111111111/)).not.toBeInTheDocument();
    expect(within(detailsPane).queryByText(/Pending Approvals/)).not.toBeInTheDocument();

    // Also verify Approval modal shows both Asia/Kolkata local time and UTC
    const nav = screen.getByRole("navigation", { name: /Main navigation/i });
    await user.click(within(nav).getByRole("link", { name: /^Approvals/i }));
    await user.click(await screen.findByRole("button", { name: /Review & Decide/i }));
    const modal = await screen.findByRole("dialog");
    expect(within(modal).getAllByText(/Asia\/Kolkata/).length).toBeGreaterThan(0);
    expect(within(modal).getAllByText(/2026-12-11T05:30:00Z/).length).toBeGreaterThan(0);
  });

  it("enforces login gate in production session mode and renders zeroed empty dashboard + NOT_CONFIGURED states", async () => {
    const user = userEvent.setup();
    let signedIn = false;

    server.use(
      http.get("*/api/v1/auth/session", () =>
        HttpResponse.json({
          authenticated: signedIn,
          environment: "production",
          local_dev_auth_enabled: false,
          google_oauth_configured: false,
          password_login_configured: true,
          csrf_token: signedIn ? "csrf-prod-123" : null,
          user: signedIn
            ? {
                id: "99999999-9999-4999-8999-999999999999",
                email: "owner@workpilot.test",
                full_name: "Workspace Owner",
                role: "admin",
                auth_mode: "session"
              }
            : null
        })
      ),
      http.post("*/api/v1/auth/login", () => {
        signedIn = true;
        return HttpResponse.json({
          authenticated: true,
          environment: "production",
          local_dev_auth_enabled: false,
          google_oauth_configured: false,
          password_login_configured: true,
          csrf_token: "csrf-prod-123",
          user: {
            id: "99999999-9999-4999-8999-999999999999",
            email: "owner@workpilot.test",
            full_name: "Workspace Owner",
            role: "admin",
            auth_mode: "session"
          }
        });
      }),
      http.get("*/api/v1/dashboard/summary", () =>
        HttpResponse.json({
          total_runs: 0,
          completed_runs: 0,
          waiting_approval_runs: 0,
          failed_or_cancelled_runs: 0,
          pending_approvals: 0,
          registered_tools: 9,
          trend: [],
          approval_distribution: [],
          tool_distribution: []
        })
      ),
      http.get("*/api/v1/runs", () =>
        HttpResponse.json({ items: [], total: 0, limit: 10, offset: 0 })
      ),
      http.get("*/api/v1/approvals", () =>
        HttpResponse.json({ items: [], total: 0, limit: 10, offset: 0 })
      ),
      http.get("*/api/v1/audit-logs", () =>
        HttpResponse.json({ items: [], total: 0, limit: 30, offset: 0 })
      ),
      http.get("*/api/v1/integrations/status", () =>
        HttpResponse.json({
          ai_provider: "gemini",
          configured_ai_provider: "gemini",
          gemini_configured: false,
          gemini_model: "gemini-2.5-flash",
          last_gemini_inference_at: null,
          integrations_provider: "google",
          oauth_configured: false,
          token_encryption_configured: false,
          account_email: null,
          granted_scopes: [],
          token_expires_at: null,
          auth_mode: "session",
          environment: "production",
          providers: {
            sheets: { mode: "google", status: "NOT_CONFIGURED", credentials_required: true },
            gmail: { mode: "google", status: "NOT_CONFIGURED", credentials_required: true },
            calendar: { mode: "google", status: "NOT_CONFIGURED", credentials_required: true }
          }
        })
      )
    );

    renderApp("/");
    expect(await screen.findByText(/Google Sign-In \(NOT_CONFIGURED\)/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Owner Email/i), "owner@workpilot.test");
    await user.type(screen.getByLabelText(/Owner Password/i), "StrongPass!123");
    await user.click(screen.getByRole("button", { name: /Sign In with Owner Credentials/i }));

    expect(await screen.findByText(/Live provider setup required/i)).toBeInTheDocument();
    expect(screen.getAllByText("NOT_CONFIGURED").length).toBeGreaterThan(0);
    expect(screen.getByText(/No workflow runs yet/i)).toBeInTheDocument();
    // Dev role switcher must never be shown in production
    expect(screen.queryByLabelText("Development Role Switcher")).not.toBeInTheDocument();
  });

  it("resets completed workflow history via confirmation dialog while preserving non-completed runs", async () => {
    const user = userEvent.setup();
    renderApp("/workspace");

    const heading = await screen.findByText("Recent Workflow History");
    const historyPanel = heading.closest("aside");
    expect(historyPanel).not.toBeNull();
    const scopedHistory = within(historyPanel as HTMLElement);

    expect(await scopedHistory.findByText(/List my recent emails/i)).toBeInTheDocument();
    expect(scopedHistory.getByText(/Check my project tracker/i)).toBeInTheDocument();

    // Open Reset History confirmation dialog
    await user.click(scopedHistory.getByRole("button", { name: /Reset History/i }));
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(
        "Are you sure you want to clear all completed workflow history? This action cannot be undone."
      )
    ).toBeInTheDocument();

    // Cancel preserves completed run
    await user.click(within(dialog).getByRole("button", { name: /^Cancel$/i }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(scopedHistory.getByText(/List my recent emails/i)).toBeInTheDocument();

    // Confirm Reset deletes only COMPLETED run and preserves WAITING_APPROVAL run
    await user.click(scopedHistory.getByRole("button", { name: /Reset History/i }));
    const confirmDialog = await screen.findByRole("dialog");
    await user.click(within(confirmDialog).getByRole("button", { name: /Confirm Reset/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(scopedHistory.queryByText(/List my recent emails/i)).not.toBeInTheDocument();
    });
    expect(scopedHistory.getByText(/Check my project tracker/i)).toBeInTheDocument();
    expect(await screen.findByText(/Workflow History Reset/i)).toBeInTheDocument();
  });
});
