import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  RefreshCw,
  ShieldAlert,
  Wrench
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  DistributionBarList,
  ExecutionTrendChart,
  SuccessRateDonut
} from "../../components/AnalyticsCharts";
import { EmptyState, ErrorBanner, LoadingState } from "../../components/DataState";
import { Badge, StatusBadge } from "../../components/StatusBadge";
import { useWorkPilot } from "../../context/WorkPilotContext";
import { ApiError, apiClient } from "../../services/apiClient";
import type {
  ApprovalDetailResponse,
  AuditLogEntry,
  DashboardSummaryResponse,
  IntegrationsStatusResponse,
  WorkflowRunResponse
} from "../../types/api";

export function OverviewPage() {
  const { refreshGlobalStatus } = useWorkPilot();
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null);
  const [runs, setRuns] = useState<WorkflowRunResponse[]>([]);
  const [approvals, setApprovals] = useState<ApprovalDetailResponse[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [integrations, setIntegrations] =
    useState<IntegrationsStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, runsRes, approvalsRes, auditRes, intRes] =
        await Promise.all([
          apiClient.getDashboardSummary(),
          apiClient.listRuns({ limit: 10, offset: 0 }),
          apiClient.listApprovals({ limit: 10, offset: 0 }),
          apiClient.listAuditLogs({ limit: 30, offset: 0 }),
          apiClient.getIntegrationsStatus()
        ]);
      setSummary(summaryRes);
      setRuns(runsRes.items);
      setApprovals(approvalsRes.items);
      setAuditLogs(auditRes.items);
      setIntegrations(intRes);
      void refreshGlobalStatus();
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ code: err.code, message: err.message });
      } else {
        setError({
          message:
            err instanceof Error
              ? err.message
              : "Failed to load dashboard data."
        });
      }
    } finally {
      setLoading(false);
    }
  }, [refreshGlobalStatus]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const metrics = useMemo(() => {
    const approvalDistribution = (summary?.approval_distribution ?? []).map((item) => ({
      label: item.label,
      count: item.count,
      colorClass:
        item.label === "CONSUMED" || item.label === "APPROVED"
          ? "bg-emerald-500"
          : item.label === "PENDING"
            ? "bg-amber-400"
            : "bg-rose-500"
    }));

    const toolDistribution = (summary?.tool_distribution ?? []).map((item) => ({
      label: item.label,
      count: item.count,
      colorClass: "bg-[#22D3EE]"
    }));

    const recentToolCalls = auditLogs
      .filter((log) => log.tool_name)
      .slice(0, 5);
    const recentErrors = auditLogs
      .filter(
        (log) =>
          log.decision === "ERROR" ||
          log.decision === "DENY" ||
          Boolean(log.error_code)
      )
      .slice(0, 5);

    return {
      approvalDistribution,
      toolDistribution,
      recentToolCalls,
      recentErrors
    };
  }, [summary, auditLogs]);

  if (loading) {
    return <LoadingState label="Loading WorkPilot AI control plane telemetry..." />;
  }

  if (error) {
    return (
      <ErrorBanner
        title="Unable to load dashboard"
        code={error.code}
        message={error.message}
        onRetry={() => void loadDashboard()}
      />
    );
  }

  const totalRuns = summary?.total_runs ?? 0;
  const completedRuns = summary?.completed_runs ?? 0;
  const waitingRuns = summary?.waiting_approval_runs ?? 0;
  const failedRuns = summary?.failed_or_cancelled_runs ?? 0;
  const pendingApprovals = summary?.pending_approvals ?? 0;
  const registeredTools = summary?.registered_tools ?? 0;

  const geminiStatus =
    integrations?.ai_provider === "mock"
      ? "MOCK"
      : integrations?.gemini_configured
        ? "READY"
        : "NOT_CONFIGURED";

  const needsSetup =
    (integrations?.ai_provider === "gemini" && !integrations?.gemini_configured) ||
    (integrations?.integrations_provider === "google" &&
      (!integrations?.oauth_configured || !integrations?.account_email));

  const kpiCards = [
    {
      label: "Total Workflow Runs",
      value: totalRuns,
      icon: Activity,
      accent: "text-[#7C5CFF]",
      sub: "Persisted in backend DB"
    },
    {
      label: "Completed Workflows",
      value: completedRuns,
      icon: CheckCircle2,
      accent: "text-emerald-400",
      sub: "Finished with grounded summary"
    },
    {
      label: "Pending Approvals",
      value: pendingApprovals,
      icon: Clock,
      accent: "text-amber-400",
      sub: "Awaiting human review"
    },
    {
      label: "Failed / Cancelled",
      value: failedRuns,
      icon: AlertCircle,
      accent: "text-rose-400",
      sub: "Requires inspection"
    },
    {
      label: "Registered Tools",
      value: registeredTools,
      icon: Wrench,
      accent: "text-[#22D3EE]",
      sub: "Schema-validated tools"
    }
  ];

  return (
    <div className="space-y-6">
      {/* Header action strip */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Control Plane Overview
          </h2>
          <p className="text-xs text-slate-400">
            Database-backed workflow metrics and live provider integration health.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-[#171D2B]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
          <Link
            to="/workspace"
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#7C5CFF] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#6D4AFF]"
          >
            Open AI Workspace
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {needsSetup && integrations && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
            <div>
              <p className="font-semibold">Live provider setup required</p>
              <p className="mt-0.5 text-amber-200/80">
                {!integrations.gemini_configured && integrations.ai_provider === "gemini"
                  ? "Gemini API key is NOT_CONFIGURED in backend/.env. "
                  : ""}
                {integrations.integrations_provider === "google" && !integrations.oauth_configured
                  ? "Google OAuth client credentials or TOKEN_ENCRYPTION_KEY are NOT_CONFIGURED. "
                  : integrations.integrations_provider === "google" && !integrations.account_email
                    ? "Google Workspace account is not connected yet."
                    : ""}
              </p>
            </div>
          </div>
          <Link
            to="/tools"
            className="rounded-lg border border-amber-400/40 bg-[#0B0D12] px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-[#171D2B]"
          >
            Configure Integrations
          </Link>
        </div>
      )}

      {/* A. KPI Cards */}
      <section aria-label="Key metrics" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="rounded-xl border border-[#252C39] bg-[#121722] p-4 transition hover:border-[#343E50]"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-400">
                  {card.label}
                </span>
                <Icon className={`h-4 w-4 ${card.accent}`} />
              </div>
              <p className="mt-2 font-mono text-2xl font-bold text-white">
                {card.value}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">{card.sub}</p>
            </div>
          );
        })}
      </section>

      {/* C. Workflow Analytics */}
      <section aria-label="Workflow analytics" className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Execution Count Over Time
            </h3>
            <span className="text-[11px] text-slate-400">
              {totalRuns} total run(s)
            </span>
          </div>
          <ExecutionTrendChart data={summary?.trend ?? []} />
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Workflow Success Rate
            </h3>
            <span className="text-[11px] text-slate-400">
              Completed / Total
            </span>
          </div>
          <SuccessRateDonut
            completed={completedRuns}
            total={totalRuns}
            waiting={waitingRuns}
            failed={failedRuns}
          />
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <h3 className="mb-4 text-sm font-semibold text-white">
            Approval Status Distribution
          </h3>
          <DistributionBarList
            items={metrics.approvalDistribution}
            emptyLabel="No approval requests recorded yet."
          />
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <h3 className="mb-4 text-sm font-semibold text-white">
            Tool Usage Distribution
          </h3>
          <DistributionBarList
            items={metrics.toolDistribution}
            emptyLabel="No tool calls recorded yet."
          />
        </div>
      </section>

      {/* D. Integration Status */}
      {integrations && (
        <section aria-label="Integration status" className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white">
                Integration & AI Provider Status
              </h3>
              <p className="text-xs text-slate-400">
                {integrations.account_email
                  ? `Connected account: ${integrations.account_email}`
                  : "No external Google account connected."}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Badge tone={integrations.environment === "production" ? "emerald" : "amber"}>
                {(integrations.environment ?? "development").toUpperCase()}
              </Badge>
              <Badge tone={integrations.integrations_provider === "google" ? "emerald" : "cyan"}>
                MODE: {integrations.integrations_provider.toUpperCase()}
              </Badge>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {["gmail", "calendar", "sheets"].map((name) => {
              const info = integrations.providers[name];
              const scopes = info?.granted_scopes ?? [];
              return (
                <div
                  key={name}
                  className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold capitalize text-white">
                      {name}
                    </span>
                    <Badge tone={info?.mode === "mock" ? "cyan" : "emerald"}>
                      {(info?.mode ?? "google").toUpperCase()}
                    </Badge>
                  </div>
                  <div className="mt-2 flex items-center justify-between text-[11px]">
                    <span className="text-slate-400">Status</span>
                    <StatusBadge status={info?.status ?? "NOT_CONFIGURED"} />
                  </div>
                  <p className="mt-2 truncate text-[11px] text-slate-500">
                    {scopes.length > 0
                      ? `${scopes.length} scope(s) granted`
                      : info?.message ?? "Not authorized"}
                  </p>
                </div>
              );
            })}
            <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-white">
                  Gemini AI
                </span>
                <Badge tone="violet">
                  {integrations.ai_provider.toUpperCase()}
                </Badge>
              </div>
              <div className="mt-2 flex items-center justify-between text-[11px]">
                <span className="text-slate-400">Status</span>
                <StatusBadge status={geminiStatus === "READY" ? "CONNECTED" : geminiStatus} />
              </div>
              <p className="mt-2 truncate font-mono text-[11px] text-slate-500">
                {integrations.gemini_model ?? "gemini-2.5-flash"}
                {integrations.last_gemini_inference_at
                  ? ` · ${new Date(integrations.last_gemini_inference_at).toLocaleTimeString()}`
                  : ""}
              </p>
            </div>
          </div>
        </section>
      )}

      {/* B. Recent Activity */}
      <section aria-label="Recent activity" className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Latest Workflow Executions
            </h3>
            <Link to="/runs" className="text-xs text-[#22D3EE] hover:underline">
              View all
            </Link>
          </div>
          {runs.length === 0 ? (
            <EmptyState
              title="No workflow runs yet"
              description="Submit your first natural-language command in AI Workspace."
            />
          ) : (
            <div className="space-y-2.5">
              {runs.slice(0, 5).map((run) => (
                <Link
                  key={run.id}
                  to={`/runs?id=${run.id}`}
                  className="block rounded-lg border border-[#252C39] bg-[#0B0D12] p-3 transition hover:border-[#7C5CFF]/50"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-medium text-slate-100">
                      {run.user_prompt}
                    </span>
                    <StatusBadge status={run.status} />
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-slate-500">
                    {run.id} · {new Date(run.created_at).toLocaleString()}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Recent Approvals
            </h3>
            <Link
              to="/approvals"
              className="text-xs text-[#22D3EE] hover:underline"
            >
              Approval Center
            </Link>
          </div>
          {approvals.length === 0 ? (
            <EmptyState
              title="No approval requests yet"
              description="Sensitive writes such as sending emails or creating events appear here."
            />
          ) : (
            <div className="space-y-2.5">
              {approvals.slice(0, 5).map((appr) => (
                <Link
                  key={appr.id}
                  to="/approvals"
                  className="block rounded-lg border border-[#252C39] bg-[#0B0D12] p-3 transition hover:border-[#7C5CFF]/50"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-medium text-slate-100">
                      {appr.tool_name}
                    </span>
                    <StatusBadge status={appr.status} />
                  </div>
                  <p className="mt-1 truncate text-[11px] text-slate-400">
                    {appr.rationale ?? `Run ${appr.run_id}`}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Recent Tool Calls
            </h3>
            <Link to="/audit" className="text-xs text-[#22D3EE] hover:underline">
              Audit Logs
            </Link>
          </div>
          {metrics.recentToolCalls.length === 0 ? (
            <EmptyState
              title="No tool calls recorded"
              description="Tool invocations are automatically logged by the backend engine."
            />
          ) : (
            <div className="space-y-2">
              {metrics.recentToolCalls.map((entry) => (
                <div
                  key={entry.id}
                  className="flex items-center justify-between rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2 text-xs"
                >
                  <div>
                    <span className="font-mono text-slate-200">
                      {entry.tool_name}
                    </span>
                    <span className="ml-2 text-[11px] text-slate-500">
                      {entry.event_type}
                    </span>
                  </div>
                  <StatusBadge status={entry.decision} />
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-white">
              <ShieldAlert className="h-4 w-4 text-rose-400" />
              Recent Errors & Policy Blocks
            </h3>
            <Link to="/audit" className="text-xs text-[#22D3EE] hover:underline">
              Inspect
            </Link>
          </div>
          {metrics.recentErrors.length === 0 ? (
            <EmptyState
              title="No errors or policy denials"
              description="Blocked tools, validation errors, and execution failures surface here."
            />
          ) : (
            <div className="space-y-2">
              {metrics.recentErrors.map((entry) => (
                <div
                  key={entry.id}
                  className="flex items-center justify-between rounded-lg border border-rose-500/25 bg-rose-500/5 px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <p className="truncate font-mono text-rose-200">
                      {entry.error_code ?? entry.event_type}
                    </p>
                    <p className="truncate text-[11px] text-slate-400">
                      {entry.tool_name ?? "workflow"} · role: {entry.actor_role}
                    </p>
                  </div>
                  <StatusBadge status={entry.decision} />
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
