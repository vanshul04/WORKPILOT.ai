import {
  ChevronLeft,
  ChevronRight,
  Lock,
  RefreshCw,
  Search,
  X
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { EmptyState, ErrorBanner, LoadingState } from "../../components/DataState";
import { JsonInspector } from "../../components/JsonInspector";
import { RoleBadge, StatusBadge } from "../../components/StatusBadge";
import { ApiError, apiClient } from "../../services/apiClient";
import type { AuditLogEntry } from "../../types/api";

const PAGE_SIZE = 20;

export function AuditLogsPage() {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  // Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [eventTypeFilter, setEventTypeFilter] = useState("");
  const [toolFilter, setToolFilter] = useState("");
  const [runIdFilter, setRunIdFilter] = useState("");
  const [decisionFilter, setDecisionFilter] = useState("");
  const [dateFilter, setDateFilter] = useState("");

  const [selectedEntry, setSelectedEntry] = useState<AuditLogEntry | null>(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    const trimmedRunId = runIdFilter.trim();
    const uuidLike =
      trimmedRunId === "" ||
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
        trimmedRunId
      );

    if (!uuidLike) {
      setError({
        code: "INVALID_FILTER",
        message: "Workflow Run ID filter must be a valid UUID."
      });
      setLoading(false);
      return;
    }

    try {
      const res = await apiClient.listAuditLogs({
        run_id: trimmedRunId || undefined,
        event_type: eventTypeFilter || undefined,
        decision: decisionFilter || undefined,
        tool_name: toolFilter || undefined,
        limit: PAGE_SIZE,
        offset
      });
      setLogs(res.items);
      setTotal(res.total);
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ code: err.code, message: err.message });
      } else {
        setError({
          message:
            err instanceof Error ? err.message : "Failed to load audit logs."
        });
      }
    } finally {
      setLoading(false);
    }
  }, [decisionFilter, eventTypeFilter, offset, runIdFilter, toolFilter]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const filteredLogs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return logs.filter((entry) => {
      if (dateFilter) {
        const day = new Date(entry.created_at).toISOString().slice(0, 10);
        if (day !== dateFilter) return false;
      }
      if (!q) return true;
      return (
        entry.event_type.toLowerCase().includes(q) ||
        (entry.tool_name ?? "").toLowerCase().includes(q) ||
        (entry.run_id ?? "").toLowerCase().includes(q) ||
        entry.actor_role.toLowerCase().includes(q) ||
        (entry.error_code ?? "").toLowerCase().includes(q)
      );
    });
  }, [logs, searchQuery, dateFilter]);

  const resetPaginationAndSet =
    (setter: (val: string) => void) => (val: string) => {
      setOffset(0);
      setter(val);
    };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-semibold text-white">Audit Logs</h2>
            <span className="inline-flex items-center gap-1 rounded-md border border-[#252C39] bg-[#121722] px-2 py-0.5 text-[11px] text-slate-300">
              <Lock className="h-3 w-3 text-[#22D3EE]" />
              Read-Only Immutable Trail
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Every tool execution, permission block, approval decision, and sanitized outcome persisted in the database.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadLogs()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-[#171D2B]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {/* Filters */}
      <div className="grid gap-2.5 rounded-xl border border-[#252C39] bg-[#121722] p-4 sm:grid-cols-2 lg:grid-cols-6">
        <div className="relative lg:col-span-2">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            aria-label="Search audit logs"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search event, tool, role, error..."
            className="w-full rounded-lg border border-[#252C39] bg-[#0B0D12] py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-[#7C5CFF] focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter by event type"
          value={eventTypeFilter}
          onChange={(e) => resetPaginationAndSet(setEventTypeFilter)(e.target.value)}
          className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
        >
          <option value="">All Event Types</option>
          <option value="TOOL_SUCCEEDED">TOOL_SUCCEEDED</option>
          <option value="TOOL_BLOCKED_APPROVAL">TOOL_BLOCKED_APPROVAL</option>
          <option value="TOOL_BLOCKED_PERMISSION">TOOL_BLOCKED_PERMISSION</option>
          <option value="TOOL_BLOCKED_UNKNOWN">TOOL_BLOCKED_UNKNOWN</option>
          <option value="TOOL_VALIDATION_FAILED">TOOL_VALIDATION_FAILED</option>
          <option value="APPROVAL_CREATED">APPROVAL_CREATED</option>
          <option value="APPROVAL_DECIDED">APPROVAL_DECIDED</option>
          <option value="APPROVAL_EXPIRED">APPROVAL_EXPIRED</option>
          <option value="PROMPT_INJECTION_DETECTED">PROMPT_INJECTION_DETECTED</option>
          <option value="WORKFLOW_CANCELLED">WORKFLOW_CANCELLED</option>
        </select>

        <select
          aria-label="Filter by tool name"
          value={toolFilter}
          onChange={(e) => resetPaginationAndSet(setToolFilter)(e.target.value)}
          className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
        >
          <option value="">All Tools</option>
          <option value="sheets.list_spreadsheets">sheets.list_spreadsheets</option>
          <option value="sheets.get_spreadsheet_rows">sheets.get_spreadsheet_rows</option>
          <option value="sheets.update_cells">sheets.update_cells</option>
          <option value="gmail.list_messages">gmail.list_messages</option>
          <option value="gmail.get_message">gmail.get_message</option>
          <option value="gmail.create_draft">gmail.create_draft</option>
          <option value="gmail.send_message">gmail.send_message</option>
          <option value="calendar.list_events">calendar.list_events</option>
          <option value="calendar.create_event">calendar.create_event</option>
        </select>

        <select
          aria-label="Filter by policy decision"
          value={decisionFilter}
          onChange={(e) => resetPaginationAndSet(setDecisionFilter)(e.target.value)}
          className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
        >
          <option value="">All Decisions</option>
          <option value="ALLOW">ALLOW</option>
          <option value="REQUIRE_APPROVAL">REQUIRE_APPROVAL</option>
          <option value="DENY">DENY</option>
          <option value="ERROR">ERROR</option>
        </select>

        <input
          type="date"
          aria-label="Filter audit logs by date"
          value={dateFilter}
          onChange={(e) => setDateFilter(e.target.value)}
          className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-[#7C5CFF] focus:outline-none"
        />

        <input
          type="text"
          aria-label="Filter by workflow run ID"
          value={runIdFilter}
          onChange={(e) => resetPaginationAndSet(setRunIdFilter)(e.target.value)}
          placeholder="Filter by exact Workflow UUID..."
          className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-[#7C5CFF] focus:outline-none sm:col-span-2 lg:col-span-6"
        />
      </div>

      {loading ? (
        <LoadingState label="Loading immutable audit logs..." />
      ) : error ? (
        <ErrorBanner
          title="Unable to load audit logs"
          code={error.code}
          message={error.message}
          onRetry={() => void loadLogs()}
        />
      ) : filteredLogs.length === 0 ? (
        <EmptyState
          title="No matching audit log entries"
          description="Adjust your filters or run a workflow in AI Workspace to generate audit records."
        />
      ) : (
        <div className="overflow-hidden rounded-2xl border border-[#252C39] bg-[#121722]">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-[#252C39] bg-[#0B0D12] text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-3">Timestamp</th>
                  <th className="px-4 py-3">Role / User</th>
                  <th className="px-4 py-3">Workflow ID</th>
                  <th className="px-4 py-3">Tool / Action</th>
                  <th className="px-4 py-3">Risk</th>
                  <th className="px-4 py-3">Decision</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3 text-right">Inspect</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#252C39]">
                {filteredLogs.map((entry) => (
                  <tr
                    key={entry.id}
                    className="transition hover:bg-[#171D2B]"
                  >
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-[11px] text-slate-300">
                      {new Date(entry.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1.5">
                        <RoleBadge role={entry.actor_role} />
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-400">
                      {entry.run_id ? `${entry.run_id.slice(0, 8)}...` : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-mono text-xs font-medium text-white">
                        {entry.tool_name ?? "—"}
                      </p>
                      <p className="text-[11px] text-slate-400">
                        {entry.event_type}
                      </p>
                    </td>
                    <td className="px-4 py-3">
                      {entry.risk_level ? (
                        <StatusBadge status={entry.risk_level} />
                      ) : (
                        <span className="text-slate-500">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={entry.decision} />
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-300">
                      {entry.duration_ms !== null ? `${entry.duration_ms}ms` : "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedEntry(entry)}
                        className="rounded-md border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-[#7C5CFF]/60 hover:text-white"
                      >
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Pagination */}
          <div className="flex items-center justify-between border-t border-[#252C39] px-4 py-3 text-xs text-slate-400">
            <span>
              Showing {offset + 1}–{Math.min(offset + logs.length, total)} of{" "}
              {total}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((prev) => Math.max(prev - PAGE_SIZE, 0))}
                className="inline-flex items-center gap-1 rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-xs text-slate-200 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-xs text-slate-200 disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Audit Event Inspection Modal */}
      {selectedEntry && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="audit-detail-title"
        >
          <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#252C39] bg-[#121722] shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#252C39] px-6 py-4">
              <div>
                <h3
                  id="audit-detail-title"
                  className="font-mono text-sm font-semibold text-white"
                >
                  {selectedEntry.event_type}
                </h3>
                <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                  Audit ID: {selectedEntry.id}
                </p>
              </div>
              <button
                type="button"
                aria-label="Close audit detail"
                onClick={() => setSelectedEntry(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-[#171D2B] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5 text-xs">
              <dl className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3">
                  <dt className="text-slate-400">Timestamp</dt>
                  <dd className="mt-1 font-mono text-slate-200">
                    {new Date(selectedEntry.created_at).toISOString()}
                  </dd>
                </div>
                <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3">
                  <dt className="text-slate-400">Actor & Role</dt>
                  <dd className="mt-1 flex items-center gap-2">
                    <RoleBadge role={selectedEntry.actor_role} />
                    <span className="font-mono text-[11px] text-slate-400">
                      {selectedEntry.actor_user_id ?? "system"}
                    </span>
                  </dd>
                </div>
                <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3">
                  <dt className="text-slate-400">Tool & Decision</dt>
                  <dd className="mt-1 flex items-center gap-2">
                    <span className="font-mono text-slate-100">
                      {selectedEntry.tool_name ?? "—"}
                    </span>
                    <StatusBadge status={selectedEntry.decision} />
                  </dd>
                </div>
                <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] p-3">
                  <dt className="text-slate-400">Workflow & Error Code</dt>
                  <dd className="mt-1 font-mono text-[11px] text-slate-200">
                    Run: {selectedEntry.run_id ?? "—"}
                    {selectedEntry.error_code
                      ? ` · Error: ${selectedEntry.error_code}`
                      : ""}
                  </dd>
                </div>
              </dl>

              {selectedEntry.sanitized_input && (
                <JsonInspector
                  label="Sanitized Input"
                  data={selectedEntry.sanitized_input}
                />
              )}
              {selectedEntry.sanitized_output && (
                <JsonInspector
                  label="Sanitized Output"
                  data={selectedEntry.sanitized_output}
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
