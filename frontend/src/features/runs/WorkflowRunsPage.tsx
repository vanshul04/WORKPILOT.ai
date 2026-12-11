import {
  ArrowDownUp,
  Ban,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ConfirmDialog,
  EmptyState,
  ErrorBanner,
  LoadingState
} from "../../components/DataState";
import { JsonInspector } from "../../components/JsonInspector";
import { Badge, StatusBadge } from "../../components/StatusBadge";
import { useWorkPilot } from "../../context/WorkPilotContext";
import { ApiError, apiClient } from "../../services/apiClient";
import { subscribeToRunEvents } from "../../services/sseClient";
import type { WorkflowRunResponse, WorkflowSSEEvent } from "../../types/api";

export function WorkflowRunsPage() {
  const { pushToast, refreshGlobalStatus } = useWorkPilot();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialParamIdRef = useRef<string | null>(searchParams.get("id"));

  const [runs, setRuns] = useState<WorkflowRunResponse[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(
    initialParamIdRef.current
  );
  const [selectedRun, setSelectedRun] = useState<WorkflowRunResponse | null>(
    null
  );
  const [detailLoading, setDetailLoading] = useState(false);
  const [streamEvents, setStreamEvents] = useState<WorkflowSSEEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  // Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [dateFilter, setDateFilter] = useState<string>("");
  const [sortOrder, setSortOrder] = useState<"newest" | "oldest">("newest");

  // Cancel confirmation
  const [cancelTarget, setCancelTarget] = useState<WorkflowRunResponse | null>(
    null
  );
  const [cancelling, setCancelling] = useState(false);

  const activeRunIdRef = useRef<string | null>(initialParamIdRef.current);
  const detailReqSeqRef = useRef(0);
  const sseCleanupRef = useRef<(() => void) | null>(null);

  const fetchRunDetail = useCallback(
    async (runId: string) => {
      const seq = ++detailReqSeqRef.current;
      activeRunIdRef.current = runId;
      setSelectedRunId(runId);
      setDetailLoading(true);
      try {
        const detail = await apiClient.getRun(runId);
        // Ignore stale out-of-order responses
        if (seq !== detailReqSeqRef.current || activeRunIdRef.current !== detail.id) {
          return;
        }
        setSelectedRun(detail);
        setRuns((prev) =>
          prev.map((item) => (item.id === detail.id ? detail : item))
        );
      } catch (err) {
        if (seq !== detailReqSeqRef.current) {
          return;
        }
        pushToast({
          tone: "error",
          title: "Failed to load run details",
          message: err instanceof Error ? err.message : "Unknown error"
        });
      } finally {
        if (seq === detailReqSeqRef.current) {
          setDetailLoading(false);
        }
      }
    },
    [pushToast]
  );

  const loadRuns = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listRuns({
        status: statusFilter || undefined,
        limit: 100,
        offset: 0
      });
      setRuns(res.items);

      const targetId =
        activeRunIdRef.current ??
        initialParamIdRef.current ??
        res.items[0]?.id ??
        null;
      initialParamIdRef.current = null;

      if (targetId) {
        const snapshot = res.items.find((r) => r.id === targetId) ?? null;
        if (snapshot) {
          setSelectedRun(snapshot);
          setSelectedRunId(snapshot.id);
          activeRunIdRef.current = snapshot.id;
        } else {
          setSelectedRun(null);
        }
        await fetchRunDetail(targetId);
      } else {
        activeRunIdRef.current = null;
        setSelectedRunId(null);
        setSelectedRun(null);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ code: err.code, message: err.message });
      } else {
        setError({
          message:
            err instanceof Error ? err.message : "Failed to load workflow runs."
        });
      }
    } finally {
      setLoading(false);
    }
  }, [fetchRunDetail, statusFilter]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const openRunDetail = useCallback(
    async (runId: string) => {
      if (runId !== activeRunIdRef.current) {
        // Clear stale state immediately before fetching the newly selected run
        setStreamEvents([]);
        const snapshot = runs.find((r) => r.id === runId) ?? null;
        setSelectedRun(snapshot);
      }
      setSearchParams({ id: runId });
      await fetchRunDetail(runId);
    },
    [fetchRunDetail, runs, setSearchParams]
  );

  // Subscribe to SSE events strictly scoped to the selected run ID
  useEffect(() => {
    sseCleanupRef.current?.();
    setStreamEvents([]);
    if (!selectedRun) {
      return;
    }
    const runId = selectedRun.id;
    sseCleanupRef.current = subscribeToRunEvents({
      runId,
      follow:
        selectedRun.status === "PENDING" ||
        selectedRun.status === "RUNNING" ||
        selectedRun.status === "WAITING_APPROVAL",
      onEvent: (evt) => {
        if (evt.run_id && evt.run_id !== activeRunIdRef.current) {
          return;
        }
        setStreamEvents((prev) => [...prev, evt]);
      }
    });
    return () => {
      sseCleanupRef.current?.();
    };
  }, [selectedRun?.id, selectedRun?.status]);

  const filteredRuns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = runs.filter((run) => {
      if (
        q &&
        !run.id.toLowerCase().includes(q) &&
        !run.user_prompt.toLowerCase().includes(q)
      ) {
        return false;
      }
      if (dateFilter) {
        const runDate = new Date(run.created_at).toISOString().slice(0, 10);
        if (runDate !== dateFilter) return false;
      }
      return true;
    });
    return list.sort((a, b) => {
      const diff =
        new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
      return sortOrder === "newest" ? -diff : diff;
    });
  }, [runs, searchQuery, dateFilter, sortOrder]);

  const confirmCancel = async () => {
    if (!cancelTarget) return;
    setCancelling(true);
    try {
      const updated = await apiClient.cancelRun(cancelTarget.id);
      if (activeRunIdRef.current === updated.id) {
        setSelectedRun(updated);
      }
      setRuns((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      pushToast({
        tone: "warning",
        title: "Workflow Cancelled",
        message: `Run ${updated.id} has been cancelled.`
      });
      await refreshGlobalStatus();
      setCancelTarget(null);
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Unable to cancel workflow",
        message: err instanceof Error ? err.message : "Cancellation failed."
      });
    } finally {
      setCancelling(false);
    }
  };

  const displayedRun =
    selectedRun && selectedRun.id === selectedRunId ? selectedRun : null;

  return (
    <div className="space-y-5">
      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#252C39] bg-[#121722] p-4">
        <div className="flex flex-1 flex-wrap items-center gap-2.5">
          <div className="relative min-w-[220px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              aria-label="Search workflow ID or prompt"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by workflow ID or prompt..."
              className="w-full rounded-lg border border-[#252C39] bg-[#0B0D12] py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-[#7C5CFF] focus:outline-none"
            />
          </div>

          <select
            aria-label="Filter by workflow status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
          >
            <option value="">All Statuses</option>
            <option value="WAITING_APPROVAL">WAITING_APPROVAL</option>
            <option value="COMPLETED">COMPLETED</option>
            <option value="RUNNING">RUNNING</option>
            <option value="FAILED">FAILED</option>
            <option value="CANCELLED">CANCELLED</option>
          </select>

          <input
            type="date"
            aria-label="Filter by creation date"
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
            className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
          />

          <button
            type="button"
            onClick={() =>
              setSortOrder((prev) => (prev === "newest" ? "oldest" : "newest"))
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 text-xs text-slate-200 hover:border-[#343E50]"
          >
            <ArrowDownUp className="h-3.5 w-3.5" />
            {sortOrder === "newest" ? "Newest First" : "Oldest First"}
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadRuns()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#171D2B] px-3 py-1.5 text-xs font-medium text-slate-200 hover:text-white"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {loading ? (
        <LoadingState label="Loading workflow runs..." />
      ) : error ? (
        <ErrorBanner
          title="Unable to load workflow runs"
          code={error.code}
          message={error.message}
          onRetry={() => void loadRuns()}
        />
      ) : filteredRuns.length === 0 ? (
        <EmptyState
          title="No matching workflow runs"
          description="Try clearing search/status filters or launch a new run in AI Workspace."
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-12">
          {/* Runs List */}
          <div className="space-y-2.5 lg:col-span-5" aria-label="Workflow runs list">
            {filteredRuns.map((run) => {
              const selected = selectedRunId === run.id;
              return (
                <button
                  key={run.id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => void openRunDetail(run.id)}
                  className={`w-full rounded-xl border p-4 text-left transition ${
                    selected
                      ? "border-[#7C5CFF] bg-[#7C5CFF]/10"
                      : "border-[#252C39] bg-[#121722] hover:border-[#343E50]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge status={run.status} />
                    <span className="font-mono text-[10px] text-slate-400">
                      {new Date(run.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs font-medium text-slate-100">
                    {run.user_prompt}
                  </p>
                  <p className="mt-1.5 font-mono text-[10px] text-slate-500">
                    ID: {run.id} · {run.steps.length} steps
                  </p>
                </button>
              );
            })}
          </div>

          {/* Selected Run Detail */}
          <div className="lg:col-span-7" aria-label="Selected workflow details">
            {displayedRun ? (
              <div className="space-y-4 rounded-2xl border border-[#252C39] bg-[#121722] p-5">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#252C39] pb-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <StatusBadge status={displayedRun.status} />
                      <span className="font-mono text-xs text-slate-400">
                        {displayedRun.ai_provider} /{" "}
                        {displayedRun.integration_provider}
                      </span>
                      {detailLoading && (
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-[#7C5CFF]" />
                      )}
                    </div>
                    <h2 className="mt-2 text-sm font-semibold text-white">
                      {displayedRun.user_prompt}
                    </h2>
                    <p className="mt-1 font-mono text-[11px] text-slate-500">
                      Run ID: {displayedRun.id}
                    </p>
                  </div>

                  {(displayedRun.status === "PENDING" ||
                    displayedRun.status === "RUNNING" ||
                    displayedRun.status === "WAITING_APPROVAL") && (
                    <button
                      type="button"
                      onClick={() => setCancelTarget(displayedRun)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/20"
                    >
                      <Ban className="h-3.5 w-3.5" />
                      Cancel Workflow
                    </button>
                  )}
                </div>

                {displayedRun.error_message && (
                  <ErrorBanner
                    title="Workflow Error Details"
                    message={displayedRun.error_message}
                  />
                )}

                {displayedRun.pending_approvals.length > 0 && (
                  <div className="space-y-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1.5 text-xs font-semibold text-amber-200">
                        <ShieldAlert className="h-4 w-4" />
                        Pending Approvals ({displayedRun.pending_approvals.length})
                      </span>
                      <Link
                        to="/approvals"
                        className="text-[11px] font-medium text-[#22D3EE] hover:underline"
                      >
                        Review in Approval Center
                      </Link>
                    </div>
                    {displayedRun.pending_approvals.map((appr) => (
                      <div
                        key={appr.id}
                        className="flex items-center justify-between rounded-lg border border-amber-500/25 bg-[#0B0D12] px-3 py-2 text-xs"
                      >
                        <span className="font-mono text-white">
                          {appr.tool_name} ({appr.id.slice(0, 8)}...)
                        </span>
                        <Badge tone="amber">{appr.status}</Badge>
                      </div>
                    ))}
                  </div>
                )}

                {displayedRun.final_summary && (
                  <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-xs leading-relaxed text-emerald-100">
                    <strong className="block text-emerald-300">
                      Final Summary
                    </strong>
                    <p className="mt-1">{displayedRun.final_summary}</p>
                  </div>
                )}

                <div className="space-y-2.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Execution Steps ({displayedRun.steps.length})
                  </h3>
                  {displayedRun.steps.map((step) => (
                    <div
                      key={step.id}
                      className="space-y-2 rounded-xl border border-[#252C39] bg-[#0B0D12] p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px] text-slate-500">
                            #{step.step_index}
                          </span>
                          <span className="font-mono text-xs font-semibold text-white">
                            {step.tool_name ?? step.step_type}
                          </span>
                          {step.risk_level && (
                            <StatusBadge status={step.risk_level} />
                          )}
                        </div>
                        <StatusBadge status={step.status} />
                      </div>
                      {step.error_message && (
                        <p className="text-xs text-rose-300">
                          {step.error_message}
                        </p>
                      )}
                      {step.tool_args && (
                        <JsonInspector label="Input Arguments" data={step.tool_args} />
                      )}
                      {step.sanitized_output && (
                        <JsonInspector
                          label="Sanitized Result"
                          data={step.sanitized_output}
                        />
                      )}
                    </div>
                  ))}
                </div>

                {streamEvents.length > 0 && (
                  <div className="space-y-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Recorded SSE Events ({streamEvents.length})
                    </h3>
                    <div className="space-y-1 font-mono text-[11px]">
                      {streamEvents.map((evt, idx) => (
                        <div
                          key={`${evt.event}-${idx}`}
                          className="flex items-center justify-between rounded border border-[#252C39] bg-[#0B0D12] px-2.5 py-1.5"
                        >
                          <span className="text-[#22D3EE]">{evt.event}</span>
                          <span className="text-slate-500">
                            {new Date(evt.timestamp).toLocaleTimeString()}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : detailLoading ? (
              <LoadingState label="Loading selected workflow details..." />
            ) : (
              <EmptyState
                title="Select a workflow run"
                description="Choose a workflow run from the left list to inspect steps and tool outputs."
              />
            )}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={cancelTarget !== null}
        title="Cancel Workflow Run?"
        description={`Cancelling run ${cancelTarget?.id ?? ""} will expire any pending approvals and halt remaining steps.`}
        confirmLabel="Cancel Workflow"
        tone="rose"
        busy={cancelling}
        onConfirm={() => void confirmCancel()}
        onCancel={() => setCancelTarget(null)}
      />
    </div>
  );
}
