import { AlertTriangle, Check, LogOut, Server, Shield, UserCheck } from "lucide-react";
import { Badge, RoleBadge, StatusBadge } from "../../components/StatusBadge";
import {
  useWorkPilot,
  type DensityPreference
} from "../../context/WorkPilotContext";
import { apiClient } from "../../services/apiClient";
import { SEEDED_DEV_USERS } from "../../services/devAuth";

export function SettingsPage() {
  const {
    currentUser,
    sessionInfo,
    devAuthEnabled,
    switchDevRole,
    logout,
    health,
    backendReachable,
    integrationsStatus,
    density,
    setDensity,
    refreshGlobalStatus
  } = useWorkPilot();

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-white">
          Application & Environment Settings
        </h2>
        <p className="text-xs text-slate-400">
          Inspect authenticated session identity, provider configuration, and workspace preferences.
        </p>
      </div>

      {/* Application & Provider Info */}
      <section className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[#252C39] bg-[#121722] p-5">
          <div className="mb-4 flex items-center gap-2">
            <Server className="h-4 w-4 text-[#22D3EE]" />
            <h3 className="text-sm font-semibold text-white">
              Backend & Provider Status
            </h3>
          </div>
          <dl className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
              <dt className="text-slate-400">Application</dt>
              <dd className="font-medium text-white">
                {health?.app_name ?? "WorkPilot AI"}
              </dd>
            </div>
            <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
              <dt className="text-slate-400">Backend API Base URL</dt>
              <dd className="font-mono text-slate-200">{apiClient.getBaseUrl()}</dd>
            </div>
            <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
              <dt className="text-slate-400">Backend API Status</dt>
              <dd>
                <StatusBadge
                  status={
                    backendReachable && health?.status === "ok"
                      ? "OK"
                      : "ERROR"
                  }
                />
              </dd>
            </div>
            <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
              <dt className="text-slate-400">Environment</dt>
              <dd>
                <Badge tone={(health?.environment ?? "development") === "production" ? "emerald" : "amber"}>
                  {(health?.environment ?? "development").toUpperCase()}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
              <dt className="text-slate-400">Active AI Provider</dt>
              <dd className="font-mono text-slate-200">
                {integrationsStatus?.ai_provider ?? health?.ai_provider ?? "gemini"}{" "}
                ({integrationsStatus?.gemini_configured ? "configured" : "NOT_CONFIGURED"})
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-slate-400">Integrations Provider</dt>
              <dd className="font-mono text-slate-200">
                {integrationsStatus?.integrations_provider ??
                  health?.integrations_provider ??
                  "google"}
              </dd>
            </div>
          </dl>
          <button
            type="button"
            onClick={() => void refreshGlobalStatus()}
            className="mt-4 rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-[#343E50]"
          >
            Re-check Backend Connectivity
          </button>
        </div>

        {/* UI Preferences & Current Profile */}
        <div className="space-y-4 rounded-2xl border border-[#252C39] bg-[#121722] p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 text-[#7C5CFF]" />
              <h3 className="text-sm font-semibold text-white">
                Authenticated Session & Preferences
              </h3>
            </div>
            {sessionInfo?.authenticated && (
              <button
                type="button"
                onClick={() => void logout()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-rose-500/40"
              >
                <LogOut className="h-3 w-3" />
                Sign out
              </button>
            )}
          </div>

          <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-4 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white">
                {currentUser.fullName}
              </span>
              <RoleBadge role={currentUser.role} />
            </div>
            <p className="mt-1 font-mono text-[11px] text-slate-400">
              {currentUser.email}
            </p>
            <p className="mt-1 font-mono text-[11px] text-slate-500">
              User ID: {currentUser.id} · Auth: {integrationsStatus?.auth_mode ?? "session"}
            </p>
            {integrationsStatus?.account_email && (
              <p className="mt-1 font-mono text-[11px] text-emerald-300">
                Connected Google Account: {integrationsStatus.account_email}
              </p>
            )}
          </div>

          <div className="space-y-2 text-xs">
            <p className="font-medium text-slate-300">Theme & Density</p>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-lg border border-[#7C5CFF]/40 bg-[#7C5CFF]/10 px-3 py-1.5 text-xs text-white">
                Dark First (#0B0D12)
              </span>
              {(["comfortable", "compact"] as DensityPreference[]).map(
                (opt) => (
                  <button
                    key={opt}
                    type="button"
                    onClick={() => setDensity(opt)}
                    className={`rounded-lg border px-3 py-1.5 text-xs capitalize transition ${
                      density === opt
                        ? "border-[#22D3EE] bg-[#22D3EE]/10 text-[#67E8F9]"
                        : "border-[#252C39] bg-[#0B0D12] text-slate-400 hover:text-white"
                    }`}
                  >
                    {opt} density
                  </button>
                )
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Development-Only Role Switcher */}
      {devAuthEnabled ? (
        <section
          aria-label="Development role switcher"
          className="rounded-2xl border border-amber-500/35 bg-[#121722] p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Shield className="h-4 w-4 text-amber-300" />
              <h3 className="text-sm font-semibold text-white">
                Development-Only RBAC Role Switcher
              </h3>
            </div>
            <Badge tone="amber">LOCAL DEV AUTH ONLY</Badge>
          </div>

          <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
            <span>
              This switcher sends <code className="font-mono">X-User-Id</code> and{" "}
              <code className="font-mono">X-User-Role</code> headers mapped to seeded database users for isolated local RBAC testing. It is{" "}
              <strong>disabled automatically when LOCAL_DEV_AUTH_ENABLED=false or APP_ENV=production</strong>.
            </span>
          </div>

          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {SEEDED_DEV_USERS.map((user) => {
              const selected = currentUser.role === user.role;
              return (
                <button
                  key={user.id}
                  type="button"
                  onClick={() => switchDevRole(user.role)}
                  className={`flex flex-col justify-between rounded-xl border p-4 text-left transition ${
                    selected
                      ? "border-[#7C5CFF] bg-[#7C5CFF]/15"
                      : "border-[#252C39] bg-[#0B0D12] hover:border-[#343E50]"
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between">
                      <RoleBadge role={user.role} />
                      {selected && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-300">
                          <Check className="h-3.5 w-3.5" />
                          Active
                        </span>
                      )}
                    </div>
                    <p className="mt-2 text-sm font-semibold text-white">
                      {user.fullName}
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-400">
                      {user.description}
                    </p>
                  </div>
                  <p className="mt-2 font-mono text-[10px] text-slate-500">
                    {user.id}
                  </p>
                </button>
              );
            })}
          </div>
        </section>
      ) : (
        <section className="rounded-2xl border border-[#252C39] bg-[#121722] p-5 text-xs text-slate-300">
          Development role switching is disabled. Active authentication mode:{" "}
          <span className="font-mono text-white">
            {integrationsStatus?.auth_mode ?? "session"}
          </span>
          .
        </section>
      )}
    </div>
  );
}
