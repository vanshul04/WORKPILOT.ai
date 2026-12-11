import {
  Clock,
  RefreshCw,
  ShieldCheck
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorBanner, LoadingState } from "../../components/DataState";
import { Badge, StatusBadge } from "../../components/StatusBadge";
import { ApiError, apiClient } from "../../services/apiClient";
import type { ApprovalDetailResponse } from "../../types/api";
import { ApprovalInspectionModal } from "./ApprovalInspectionModal";

type ApprovalFilterTab = "ALL" | "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";

function summarizeArgs(args: Record<string, unknown>): string {
  if (typeof args.subject === "string") {
    return `Subject: ${args.subject}`;
  }
  if (typeof args.title === "string") {
    const tzInfo = args.local_start_iso
      ? `${String(args.local_start_iso)} [${String(args.timezone ?? "UTC")}] / ${String(args.start_iso ?? "")}`
      : String(args.start_iso ?? "");
    return `Event: ${args.title} (${tzInfo})`;
  }
  if (typeof args.range_name === "string") {
    return `Sheet: ${String(args.spreadsheet_id ?? "")} (${args.range_name})`;
  }
  return JSON.stringify(args).slice(0, 90);
}

export function ApprovalsPage() {
  const [approvals, setApprovals] = useState<ApprovalDetailResponse[]>([]);
  const [activeTab, setActiveTab] = useState<ApprovalFilterTab>("PENDING");
  const [selectedApproval, setSelectedApproval] =
    useState<ApprovalDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  const loadApprovals = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listApprovals({ limit: 100, offset: 0 });
      setApprovals(res.items);
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ code: err.code, message: err.message });
      } else {
        setError({
          message:
            err instanceof Error ? err.message : "Failed to load approvals."
        });
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadApprovals();
  }, [loadApprovals]);

  const counts = useMemo(() => {
    const map = {
      ALL: approvals.length,
      PENDING: 0,
      APPROVED: 0,
      REJECTED: 0,
      EXPIRED: 0
    };
    for (const item of approvals) {
      if (item.status === "PENDING") map.PENDING += 1;
      else if (item.status === "APPROVED" || item.status === "CONSUMED") {
        map.APPROVED += 1;
      } else if (item.status === "REJECTED") map.REJECTED += 1;
      else if (item.status === "EXPIRED") map.EXPIRED += 1;
    }
    return map;
  }, [approvals]);

  const visibleApprovals = useMemo(() => {
    if (activeTab === "ALL") return approvals;
    if (activeTab === "APPROVED") {
      return approvals.filter(
        (a) => a.status === "APPROVED" || a.status === "CONSUMED"
      );
    }
    return approvals.filter((a) => a.status === activeTab);
  }, [approvals, activeTab]);

  const tabs: Array<{ key: ApprovalFilterTab; label: string }> = [
    { key: "PENDING", label: `Pending (${counts.PENDING})` },
    { key: "APPROVED", label: `Approved / Executed (${counts.APPROVED})` },
    { key: "REJECTED", label: `Rejected (${counts.REJECTED})` },
    { key: "EXPIRED", label: `Expired (${counts.EXPIRED})` },
    { key: "ALL", label: `All (${counts.ALL})` }
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">Approval Center</h2>
          <p className="text-xs text-slate-400">
            Backend-enforced HITL gate. Sensitive operations remain blocked until verified by an approver or admin.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadApprovals()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#171D2B]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {/* Filter Tabs */}
      <div
        role="tablist"
        aria-label="Approval status filters"
        className="flex flex-wrap gap-2 border-b border-[#252C39] pb-3"
      >
        {tabs.map((tab) => {
          const active = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => setActiveTab(tab.key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                active
                  ? "border border-[#7C5CFF]/50 bg-[#7C5CFF]/15 text-white"
                  : "border border-[#252C39] bg-[#121722] text-slate-400 hover:text-slate-200"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {loading ? (
        <LoadingState label="Loading approval requests..." />
      ) : error ? (
        <ErrorBanner
          title="Unable to load approvals"
          code={error.code}
          message={error.message}
          onRetry={() => void loadApprovals()}
        />
      ) : visibleApprovals.length === 0 ? (
        <EmptyState
          title={`No ${activeTab.toLowerCase()} approvals`}
          description="Approval requests appear here automatically when an AI workflow proposes sending an email, creating a calendar event, or modifying spreadsheet cells."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {visibleApprovals.map((appr) => (
            <article
              key={appr.id}
              className="flex flex-col justify-between rounded-2xl border border-[#252C39] bg-[#121722] p-5 transition hover:border-[#343E50]"
            >
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-[#7C5CFF]" />
                    <span className="font-mono text-xs font-semibold text-white">
                      {appr.tool_name}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge tone="rose">{appr.risk_level}</Badge>
                    <StatusBadge status={appr.status} />
                  </div>
                </div>

                <p className="text-xs font-medium text-slate-200">
                  {summarizeArgs(appr.proposed_args)}
                </p>

                {appr.rationale && (
                  <p className="text-xs leading-relaxed text-slate-400">
                    {appr.rationale}
                  </p>
                )}

                <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-2.5 font-mono text-[11px] text-slate-300">
                  {JSON.stringify(appr.proposed_args)}
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#252C39] pt-3 text-[11px]">
                <div className="space-y-0.5 text-slate-400">
                  <Link
                    to={`/runs?id=${appr.run_id}`}
                    className="block font-mono text-[#22D3EE] hover:underline"
                  >
                    Run: {appr.run_id.slice(0, 12)}...
                  </Link>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3 w-3" />
                    Expires: {new Date(appr.expires_at).toLocaleString()}
                  </span>
                </div>

                <button
                  type="button"
                  onClick={() => setSelectedApproval(appr)}
                  className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                    appr.status === "PENDING"
                      ? "bg-[#7C5CFF] text-white hover:bg-[#6D4AFF]"
                      : "border border-[#252C39] bg-[#171D2B] text-slate-200 hover:text-white"
                  }`}
                >
                  {appr.status === "PENDING" ? "Review & Decide" : "Inspect"}
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      <ApprovalInspectionModal
        approval={selectedApproval}
        open={selectedApproval !== null}
        onClose={() => setSelectedApproval(null)}
        onDecided={async () => {
          await loadApprovals();
        }}
      />
    </div>
  );
}
