import {
  Activity,
  Bell,
  Bot,
  CheckCircle2,
  ClipboardList,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings,
  ShieldCheck,
  Sparkles,
  Wrench,
  X
} from "lucide-react";
import { useState, type PropsWithChildren } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useWorkPilot } from "../context/WorkPilotContext";
import { SEEDED_DEV_USERS } from "../services/devAuth";
import type { UserRole } from "../types/api";
import { Badge, RoleBadge } from "./StatusBadge";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  badgeCount?: number;
}

const PAGE_TITLES: Record<string, string> = {
  "/": "Overview",
  "/workspace": "AI Workspace",
  "/runs": "Workflow Runs",
  "/approvals": "Approvals",
  "/tools": "Tools & Integrations",
  "/audit": "Audit Logs",
  "/settings": "Settings"
};

export function AppShell({ children }: PropsWithChildren) {
  const {
    currentUser,
    sessionInfo,
    devAuthEnabled,
    switchDevRole,
    logout,
    health,
    backendReachable,
    pendingApprovalsCount,
    density,
    toasts,
    dismissToast
  } = useWorkPilot();

  const [mobileOpen, setMobileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  const navItems: NavItem[] = [
    { to: "/", label: "Overview", icon: LayoutDashboard },
    { to: "/workspace", label: "AI Workspace", icon: Sparkles },
    { to: "/runs", label: "Workflow Runs", icon: Activity },
    {
      to: "/approvals",
      label: "Approvals",
      icon: ShieldCheck,
      badgeCount: pendingApprovalsCount
    },
    { to: "/tools", label: "Tools & Integrations", icon: Wrench },
    { to: "/audit", label: "Audit Logs", icon: ClipboardList },
    { to: "/settings", label: "Settings", icon: Settings }
  ];

  const currentTitle = PAGE_TITLES[location.pathname] ?? "WorkPilot AI";
  const mainPadding = density === "compact" ? "p-4 lg:p-5" : "p-5 lg:p-7";

  const renderNavLinks = (onNavigate?: () => void) => (
    <nav aria-label="Main navigation" className="space-y-1 px-3 py-4">
      {navItems.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            onClick={onNavigate}
            className={({ isActive }) =>
              `flex items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition ${
                isActive
                  ? "border border-[#7C5CFF]/40 bg-[#7C5CFF]/15 text-white"
                  : "border border-transparent text-slate-400 hover:bg-[#171D2B] hover:text-slate-100"
              }`
            }
          >
            <span className="flex items-center gap-2.5">
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </span>
            {item.badgeCount !== undefined && item.badgeCount > 0 && (
              <span className="rounded-full bg-amber-500/20 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
                {item.badgeCount}
              </span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-[#0B0D12] text-slate-100">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-[#252C39] bg-[#121722] lg:flex">
        <div className="flex h-16 items-center gap-3 border-b border-[#252C39] px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#7C5CFF] text-white shadow-sm">
            <Bot className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-white">
              WorkPilot AI
            </p>
            <p className="text-[11px] text-slate-400">Workspace Control Plane</p>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">{renderNavLinks()}</div>

        <div className="border-t border-[#252C39] p-4">
          <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-400">Environment</span>
              <Badge tone={(health?.environment ?? sessionInfo?.environment) === "production" ? "emerald" : "amber"}>
                {(health?.environment ?? sessionInfo?.environment ?? "development").toUpperCase()}
              </Badge>
            </div>
            <div className="mt-2 flex items-center justify-between">
              <span className="text-slate-400">Integrations</span>
              <Badge tone={health?.integrations_provider === "google" ? "emerald" : "cyan"}>
                {(health?.integrations_provider ?? "google").toUpperCase()}
              </Badge>
            </div>
            <div className="mt-2 flex items-center justify-between">
              <span className="text-slate-400">AI Engine</span>
              <span className="font-mono text-[11px] text-slate-200">
                {(health?.ai_provider ?? "gemini").toUpperCase()}
              </span>
            </div>
          </div>
        </div>
      </aside>

      {/* Mobile Sidebar Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-black/70"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-64 flex-col border-r border-[#252C39] bg-[#121722]">
            <div className="flex h-16 items-center justify-between border-b border-[#252C39] px-5">
              <span className="text-sm font-semibold text-white">WorkPilot AI</span>
              <button
                type="button"
                aria-label="Close navigation"
                onClick={() => setMobileOpen(false)}
                className="rounded-md p-1 text-slate-400 hover:bg-[#171D2B] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {renderNavLinks(() => setMobileOpen(false))}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-[#252C39] bg-[#0B0D12]/95 px-4 backdrop-blur lg:px-7">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-[#252C39] bg-[#121722] p-2 text-slate-300 hover:text-white lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-white">
                {currentTitle}
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-2.5 sm:gap-3">
            {/* Backend Health Indicator */}
            <div
              className="hidden items-center gap-2 rounded-lg border border-[#252C39] bg-[#121722] px-2.5 py-1.5 text-xs sm:flex"
              title="FastAPI backend status"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  backendReachable && health?.status === "ok"
                    ? "bg-emerald-400"
                    : "bg-rose-400"
                }`}
              />
              <span className="text-slate-300">
                {backendReachable && health?.status === "ok"
                  ? "Backend Online"
                  : "Backend Offline"}
              </span>
            </div>

            {/* Notifications */}
            <div className="relative">
              <button
                type="button"
                aria-label="Notifications"
                onClick={() => setNotifOpen((prev) => !prev)}
                className="relative rounded-lg border border-[#252C39] bg-[#121722] p-2 text-slate-300 transition hover:bg-[#171D2B] hover:text-white"
              >
                <Bell className="h-4 w-4" />
                {pendingApprovalsCount > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-slate-950">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="absolute right-0 mt-2 w-72 rounded-xl border border-[#252C39] bg-[#121722] p-3 shadow-2xl">
                  <div className="flex items-center justify-between border-b border-[#252C39] pb-2">
                    <span className="text-xs font-semibold text-white">
                      Notifications
                    </span>
                    <button
                      type="button"
                      onClick={() => setNotifOpen(false)}
                      className="text-xs text-slate-400 hover:text-white"
                    >
                      Close
                    </button>
                  </div>
                  <div className="mt-2 space-y-2 text-xs">
                    {pendingApprovalsCount > 0 ? (
                      <button
                        type="button"
                        onClick={() => {
                          setNotifOpen(false);
                          navigate("/approvals");
                        }}
                        className="w-full rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-left transition hover:bg-amber-500/15"
                      >
                        <p className="font-semibold text-amber-200">
                          {pendingApprovalsCount} pending approval(s)
                        </p>
                        <p className="mt-0.5 text-amber-200/80">
                          Review sensitive actions in Approval Center.
                        </p>
                      </button>
                    ) : (
                      <p className="py-3 text-center text-slate-400">
                        No pending approval notifications.
                      </p>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Dev Role Switcher + User Profile */}
            {devAuthEnabled ? (
              <div className="flex items-center gap-2 rounded-lg border border-[#252C39] bg-[#121722] px-2.5 py-1">
                <div className="hidden text-right md:block">
                  <p className="text-xs font-medium text-slate-200">
                    {currentUser.fullName}
                  </p>
                  <p className="font-mono text-[10px] text-slate-400">
                    dev-auth
                  </p>
                </div>
                <label htmlFor="topbar-role-switcher" className="sr-only">
                  Development Role Switcher
                </label>
                <select
                  id="topbar-role-switcher"
                  aria-label="Development Role Switcher"
                  value={currentUser.role}
                  onChange={(e) => switchDevRole(e.target.value as UserRole)}
                  className="rounded border border-[#252C39] bg-[#0B0D12] px-2 py-1 text-xs font-medium text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
                >
                  {SEEDED_DEV_USERS.map((user) => (
                    <option key={user.id} value={user.role}>
                      {user.role}
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="flex items-center gap-2 rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5">
                <span className="text-xs font-medium text-slate-200">
                  {currentUser.fullName}
                </span>
                <RoleBadge role={currentUser.role} />
                <button
                  type="button"
                  title="Sign out"
                  aria-label="Sign out"
                  onClick={() => void logout()}
                  className="ml-1 rounded p-1 text-slate-400 transition hover:bg-[#171D2B] hover:text-white"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        </header>

        {/* Main Workspace Content */}
        <main className={`mx-auto w-full max-w-7xl flex-1 ${mainPadding}`}>
          {children}
        </main>
      </div>

      {/* Toast Stack */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2"
        >
          {toasts.map((toast) => (
            <div
              key={toast.id}
              className="flex items-start justify-between gap-2 rounded-xl border border-[#252C39] bg-[#121722] p-3 shadow-xl"
            >
              <div className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#22D3EE]" />
                <div>
                  <p className="text-xs font-semibold text-white">
                    {toast.title}
                  </p>
                  {toast.message && (
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      {toast.message}
                    </p>
                  )}
                </div>
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismissToast(toast.id)}
                className="text-xs text-slate-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
