import {
  AlertTriangle,
  Calendar,
  ChevronDown,
  ChevronRight,
  FileSpreadsheet,
  Link2,
  Mail,
  PlugZap,
  RefreshCw,
  ShieldCheck,
  Unplug
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { EmptyState, ErrorBanner, LoadingState } from "../../components/DataState";
import { JsonInspector } from "../../components/JsonInspector";
import { Badge, RoleBadge, StatusBadge } from "../../components/StatusBadge";
import { useWorkPilot } from "../../context/WorkPilotContext";
import { ApiError, apiClient } from "../../services/apiClient";
import type { IntegrationsStatusResponse, ToolMetadata } from "../../types/api";

const PROVIDER_META: Record<
  string,
  { title: string; icon: typeof FileSpreadsheet; accent: string }
> = {
  sheets: {
    title: "Google Sheets",
    icon: FileSpreadsheet,
    accent: "text-emerald-400"
  },
  gmail: {
    title: "Gmail",
    icon: Mail,
    accent: "text-[#22D3EE]"
  },
  calendar: {
    title: "Google Calendar",
    icon: Calendar,
    accent: "text-[#7C5CFF]"
  }
};

function ToolCard({ tool }: { tool: ToolMetadata }) {
  const [showSchema, setShowSchema] = useState(false);

  return (
    <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="font-mono text-xs font-semibold text-white">
            {tool.name}
          </h4>
          <p className="mt-1 text-xs leading-relaxed text-slate-300">
            {tool.description}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusBadge status={tool.risk_level} />
          <Badge tone={tool.requires_approval ? "amber" : "neutral"}>
            {tool.requires_approval ? "Approval Required" : "No Approval"}
          </Badge>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#252C39] pt-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-slate-400">Allowed Roles:</span>
          {tool.allowed_roles.map((role) => (
            <RoleBadge key={role} role={role} />
          ))}
        </div>
        <button
          type="button"
          onClick={() => setShowSchema((prev) => !prev)}
          className="inline-flex items-center gap-1 text-[11px] font-medium text-[#22D3EE] hover:underline"
        >
          {showSchema ? (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              Hide Input Schema
            </>
          ) : (
            <>
              <ChevronRight className="h-3.5 w-3.5" />
              View Input Schema
            </>
          )}
        </button>
      </div>

      {showSchema && (
        <div className="mt-3">
          <JsonInspector label="Pydantic JSON Schema" data={tool.input_schema} />
        </div>
      )}
    </div>
  );
}

export function ToolsIntegrationsPage() {
  const { pushToast, refreshGlobalStatus } = useWorkPilot();
  const [searchParams, setSearchParams] = useSearchParams();
  const [tools, setTools] = useState<ToolMetadata[]>([]);
  const [integrations, setIntegrations] =
    useState<IntegrationsStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [toolsRes, intRes] = await Promise.all([
        apiClient.listTools(),
        apiClient.getIntegrationsStatus()
      ]);
      setTools(toolsRes.items);
      setIntegrations(intRes);
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ code: err.code, message: err.message });
      } else {
        setError({
          message:
            err instanceof Error
              ? err.message
              : "Failed to load tools and integration status."
        });
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    const googleParam = searchParams.get("google");
    const oauthErr = searchParams.get("oauth_error");
    if (googleParam === "connected") {
      pushToast({
        tone: "success",
        title: "Google Workspace Connected",
        message: "Encrypted OAuth credentials verified and persisted."
      });
      setSearchParams({});
      void loadData();
      void refreshGlobalStatus();
    } else if (oauthErr) {
      pushToast({
        tone: "error",
        title: "Google OAuth Failed",
        message: oauthErr
      });
      setSearchParams({});
    }
  }, [searchParams, setSearchParams, pushToast, loadData, refreshGlobalStatus]);

  const handleConnectGoogle = async () => {
    setActionBusy(true);
    try {
      const res = await apiClient.startGoogleConnect();
      window.location.assign(res.authorization_url);
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Unable to start Google OAuth",
        message: err instanceof ApiError ? err.message : "OAuth setup is incomplete."
      });
      setActionBusy(false);
    }
  };

  const handleDisconnectGoogle = async () => {
    setActionBusy(true);
    try {
      await apiClient.disconnectGoogle();
      setConfirmDisconnect(false);
      pushToast({
        tone: "info",
        title: "Google Account Disconnected",
        message: "Stored OAuth credentials were revoked and cleared."
      });
      await loadData();
      await refreshGlobalStatus();
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Disconnect failed",
        message: err instanceof ApiError ? err.message : "Unable to disconnect Google account."
      });
    } finally {
      setActionBusy(false);
    }
  };

  const groupedTools = useMemo(() => {
    const groups: Record<string, ToolMetadata[]> = {
      sheets: [],
      gmail: [],
      calendar: []
    };
    for (const tool of tools) {
      if (!groups[tool.provider]) {
        groups[tool.provider] = [];
      }
      groups[tool.provider].push(tool);
    }
    return groups;
  }, [tools]);

  if (loading) {
    return <LoadingState label="Loading registered tools and provider statuses..." />;
  }

  if (error) {
    return (
      <ErrorBanner
        title="Unable to load tools & integrations"
        code={error.code}
        message={error.message}
        onRetry={() => void loadData()}
      />
    );
  }

  const isGoogleMode = integrations?.integrations_provider === "google";
  const isConnectedGoogle = Boolean(isGoogleMode && integrations?.account_email);
  const canConnectGoogle = Boolean(
    isGoogleMode &&
      integrations?.oauth_configured &&
      integrations?.token_encryption_configured
  );

  const geminiStatus =
    integrations?.ai_provider === "mock"
      ? "MOCK"
      : integrations?.gemini_configured
        ? "CONNECTED"
        : "NOT_CONFIGURED";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Tools Catalog & Integrations
          </h2>
          <p className="text-xs text-slate-400">
            Manage real Google Workspace OAuth credentials and inspect registered Pydantic tools.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isGoogleMode && canConnectGoogle && !isConnectedGoogle && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void handleConnectGoogle()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#7C5CFF] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#6D4AFF] disabled:opacity-50"
            >
              <Link2 className="h-3.5 w-3.5" />
              Connect Google Workspace
            </button>
          )}
          {isConnectedGoogle && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => setConfirmDisconnect(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
            >
              <Unplug className="h-3.5 w-3.5" />
              Disconnect Google
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#171D2B]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {confirmDisconnect && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-100">
          <span>
            Revoke and delete stored OAuth tokens for{" "}
            <strong className="font-mono">{integrations?.account_email}</strong>? Gmail, Calendar, and Sheets tools will stop executing until reconnected.
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setConfirmDisconnect(false)}
              className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 text-xs text-slate-200"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void handleDisconnectGoogle()}
              className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              Confirm Disconnect
            </button>
          </div>
        </div>
      )}

      {/* Integrations Status Section */}
      {integrations && (
        <section
          aria-label="Workspace integrations status"
          className="rounded-2xl border border-[#252C39] bg-[#121722] p-5"
        >
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <PlugZap className="h-4 w-4 text-[#22D3EE]" />
              <h3 className="text-sm font-semibold text-white">
                Provider Connections
              </h3>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={isGoogleMode ? "emerald" : "cyan"}>
                INTEGRATIONS: {integrations.integrations_provider.toUpperCase()}
              </Badge>
              <Badge tone="violet">
                AI: {integrations.ai_provider.toUpperCase()}
              </Badge>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {(["gmail", "calendar", "sheets"] as const).map((providerKey) => {
              const info = integrations.providers[providerKey];
              const isMock = info?.mode === "mock";
              const scopes = info?.granted_scopes ?? [];
              return (
                <div
                  key={providerKey}
                  className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-4"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-semibold capitalize text-white">
                      {providerKey}
                    </span>
                    <Badge tone={isMock ? "cyan" : "emerald"}>
                      {isMock ? "MOCK" : "GOOGLE"}
                    </Badge>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs">
                    <span className="text-slate-400">Connection</span>
                    <StatusBadge status={info?.status ?? "NOT_CONFIGURED"} />
                  </div>
                  {info?.account_email && (
                    <p className="mt-2 truncate font-mono text-[11px] text-slate-300">
                      {info.account_email}
                    </p>
                  )}
                  <p className="mt-1.5 text-[11px] text-slate-400">
                    {scopes.length > 0
                      ? `Scopes: ${scopes.map((s) => s.split("/").pop()).join(", ")}`
                      : info?.message ?? "Not authorized."}
                  </p>
                </div>
              );
            })}

            <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-white">
                  AI Provider
                </span>
                <Badge tone="violet">
                  {integrations.ai_provider.toUpperCase()}
                </Badge>
              </div>
              <div className="mt-3 flex items-center justify-between text-xs">
                <span className="text-slate-400">Status</span>
                <StatusBadge status={geminiStatus} />
              </div>
              <p className="mt-2 font-mono text-[11px] text-slate-300">
                Model: {integrations.gemini_model ?? "gemini-2.5-flash"}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {integrations.last_gemini_inference_at
                  ? `Last inference: ${new Date(integrations.last_gemini_inference_at).toLocaleString()}`
                  : integrations.gemini_configured
                    ? "API key configured; no runs completed yet."
                    : "Set GEMINI_API_KEY in backend/.env."}
              </p>
            </div>
          </div>

          {isGoogleMode && !canConnectGoogle && (
            <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-100">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
              <span>
                Google OAuth is <strong className="font-mono">NOT_CONFIGURED</strong>. Set <code className="font-mono">GOOGLE_CLIENT_ID</code>, <code className="font-mono">GOOGLE_CLIENT_SECRET</code>, <code className="font-mono">GOOGLE_REDIRECT_URI</code>, and <code className="font-mono">TOKEN_ENCRYPTION_KEY</code> in <code className="font-mono">backend/.env</code> (see <code className="font-mono">docs/CREDENTIAL_SETUP.md</code>), then restart the backend.
              </span>
            </div>
          )}

          {integrations.integrations_provider === "mock" && (
            <div className="mt-4 flex items-center gap-2 rounded-xl border border-[#22D3EE]/25 bg-[#22D3EE]/5 px-3.5 py-2.5 text-xs text-slate-300">
              <ShieldCheck className="h-4 w-4 shrink-0 text-[#22D3EE]" />
              <span>
                Running in isolated <strong>MOCK</strong> test/development mode. Production deployments require <code className="font-mono">INTEGRATIONS_PROVIDER=google</code>.
              </span>
            </div>
          )}
        </section>
      )}

      {/* Registered Tools Catalog */}
      {tools.length === 0 ? (
        <EmptyState
          title="No tools registered"
          description="The backend tool registry returned zero tools."
        />
      ) : (
        <div className="space-y-5">
          {(["sheets", "gmail", "calendar"] as const).map((providerKey) => {
            const list = groupedTools[providerKey] ?? [];
            const meta = PROVIDER_META[providerKey];
            const Icon = meta.icon;
            return (
              <section
                key={providerKey}
                aria-label={`${meta.title} tools`}
                className="rounded-2xl border border-[#252C39] bg-[#121722] p-5"
              >
                <div className="mb-4 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Icon className={`h-4 w-4 ${meta.accent}`} />
                    <h3 className="text-sm font-semibold text-white">
                      {meta.title}
                    </h3>
                  </div>
                  <Badge tone="neutral">{list.length} tools</Badge>
                </div>
                <div className="space-y-3">
                  {list.map((tool) => (
                    <ToolCard key={tool.name} tool={tool} />
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
