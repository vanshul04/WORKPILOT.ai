import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Loader2,
  Play,
  Radio,
  ShieldAlert,
  Sparkles,
  Trash2
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorBanner } from "../../components/DataState";
import { JsonInspector } from "../../components/JsonInspector";
import { Badge, StatusBadge } from "../../components/StatusBadge";
import { useWorkPilot } from "../../context/WorkPilotContext";
import { ApiError, apiClient } from "../../services/apiClient";
import {
  subscribeToRunEvents,
  type SSEConnectionState
} from "../../services/sseClient";
import type {
  ApprovalDetailResponse,
  WorkflowRunResponse,
  WorkflowSSEEvent,
  WorkflowStepSchema
} from "../../types/api";
import { ApprovalInspectionModal } from "../approvals/ApprovalInspectionModal";

const EXAMPLE_PROMPTS = [
  "Check my project tracker, identify delayed tasks, draft an email to the project manager explaining the delays, and schedule a follow-up meeting.",
  "Check my project tracker, identify delayed tasks, draft and send an email to the project manager explaining the delays, and schedule a follow-up meeting.",
  "List upcoming calendar events and check recent email messages."
];

type ExecutionStage =
  | "Planning"
  | "Reading data"
  | "Creating drafts"
  | "Awaiting approval"
  | "Executing approved actions"
  | "Completed"
  | "Failed";

function deriveExecutionStage(
  run: WorkflowRunResponse | null,
  events: WorkflowSSEEvent[]
): ExecutionStage | null {
  if (!run) return null;
  if (run.status === "COMPLETED") return "Completed";
  if (run.status === "FAILED" || run.status === "CANCELLED") return "Failed";
  if (run.status === "WAITING_APPROVAL") return "Awaiting approval";

  const lastToolEvent = [...events]
    .reverse()
    .find((e) => e.event === "tool.started" || e.event === "tool.completed");
  if (lastToolEvent) {
    const risk = String(lastToolEvent.data.risk_level ?? "");
    if (risk === "WRITE_SENSITIVE") return "Executing approved actions";
    if (risk === "DRAFT") return "Creating drafts";
    if (risk === "READ") return "Reading data";
  }

  const lastStep = run.steps[run.steps.length - 1];
  if (!lastStep || lastStep.step_type === "PLAN") return "Planning";
  if (lastStep.risk_level === "WRITE_SENSITIVE")
    return "Executing approved actions";
  if (lastStep.risk_level === "DRAFT") return "Creating drafts";
  if (lastStep.risk_level === "READ") return "Reading data";
  return "Planning";
}

function StepRow({ step }: { step: WorkflowStepSchema }) {
  const [expanded, setExpanded] = useState(
    step.tool_name === "sheets.get_spreadsheet_rows" ||
      step.tool_name === "gmail.create_draft"
  );

  const planSteps =
    step.step_type === "PLAN" &&
    step.sanitized_output &&
    Array.isArray(step.sanitized_output.steps)
      ? (step.sanitized_output.steps as Array<{
          step_description?: string;
          tool_name?: string;
        }>)
      : null;

  return (
    <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-3.5">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-3 text-left"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          {expanded ? (
            <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
          ) : (
            <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
          )}
          <span className="font-mono text-[11px] text-slate-500">
            #{step.step_index}
          </span>
          <span className="truncate font-mono text-xs font-semibold text-white">
            {step.tool_name ?? step.step_type}
          </span>
          {step.risk_level && <StatusBadge status={step.risk_level} />}
        </div>
        <StatusBadge status={step.status} />
      </button>

      {planSteps && expanded && (
        <ol className="mt-3 space-y-1.5 border-t border-[#252C39] pt-3 text-xs text-slate-300">
          {planSteps.map((ps, idx) => (
            <li key={idx} className="flex items-start gap-2">
              <span className="font-mono text-[11px] text-[#22D3EE]">
                {idx + 1}.
              </span>
              <span>
                {ps.step_description}{" "}
                {ps.tool_name && (
                  <code className="rounded bg-[#121722] px-1.5 py-0.5 font-mono text-[11px] text-slate-400">
                    {ps.tool_name}
                  </code>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}

      {expanded && !planSteps && (
        <div className="mt-3 space-y-2.5 border-t border-[#252C39] pt-3">
          {step.error_message && (
            <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-2.5 text-xs text-rose-200">
              {step.error_message}
            </div>
          )}
          {step.tool_args && (
            <JsonInspector label="Tool Input Arguments" data={step.tool_args} />
          )}
          {step.sanitized_output && (
            <JsonInspector
              label="Sanitized Output"
              data={step.sanitized_output}
            />
          )}
        </div>
      )}
    </div>
  );
}

export function AIWorkspacePage() {
  const { currentUser, integrationsStatus, pushToast, refreshGlobalStatus } = useWorkPilot();

  const [prompt, setPrompt] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<{
    code?: string;
    message: string;
  } | null>(null);
  const [history, setHistory] = useState<WorkflowRunResponse[]>([]);
  const [activeRun, setActiveRun] = useState<WorkflowRunResponse | null>(null);
  const [events, setEvents] = useState<WorkflowSSEEvent[]>([]);
  const [sseState, setSseState] = useState<SSEConnectionState>("idle");
  const [modalApproval, setModalApproval] =
    useState<ApprovalDetailResponse | null>(null);
  const [showResetDialog, setShowResetDialog] = useState(false);
  const [resettingHistory, setResettingHistory] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  const cleanupRef = useRef<(() => void) | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      const res = await apiClient.listRuns({ limit: 15, offset: 0 });
      setHistory(res.items);
    } catch {
      // Non-fatal in workspace history sidebar
    }
  }, []);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const refreshRun = useCallback(async (runId: string) => {
    try {
      const latest = await apiClient.getRun(runId);
      setActiveRun(latest);
      setHistory((prev) => {
        const filtered = prev.filter((r) => r.id !== latest.id);
        return [latest, ...filtered].slice(0, 15);
      });
    } catch {
      // handled by caller
    }
  }, []);

  const attachEventStream = useCallback(
    (runId: string) => {
      cleanupRef.current?.();
      setEvents([]);
      cleanupRef.current = subscribeToRunEvents({
        runId,
        follow: true,
        onStateChange: setSseState,
        onEvent: (evt) => {
          setEvents((prev) => [...prev, evt]);
          if (
            evt.event === "tool.completed" ||
            evt.event === "approval.required" ||
            evt.event === "approval.decided" ||
            evt.event === "workflow.completed" ||
            evt.event === "workflow.failed"
          ) {
            void refreshRun(runId);
            void refreshGlobalStatus();
          }
        },
        onError: (err) => {
          pushToast({
            tone: "warning",
            title: "SSE stream interrupted",
            message: err.message
          });
        }
      });
    },
    [pushToast, refreshGlobalStatus, refreshRun]
  );

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
    };
  }, []);

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = prompt.trim();
    if (trimmed.length < 3) {
      setSubmitError({
        code: "VALIDATION_ERROR",
        message: "Please enter a workspace instruction of at least 3 characters."
      });
      return;
    }

    setSubmitting(true);
    setSubmitError(null);

    try {
      const created = await apiClient.createRun(trimmed);
      setActiveRun(created);
      setHistory((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
      attachEventStream(created.id);
      void refreshGlobalStatus();
    } catch (err) {
      if (err instanceof ApiError) {
        setSubmitError({
          code: err.code,
          message:
            err.status === 403
              ? `Role '${currentUser.role}' cannot launch workflows. Switch to 'operator', 'approver', or 'admin'.`
              : err.message
        });
      } else {
        setSubmitError({
          message:
            err instanceof Error ? err.message : "Failed to submit workflow."
        });
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmResetHistory = async () => {
    setResettingHistory(true);
    setResetError(null);
    try {
      const res = await apiClient.resetCompletedHistory();
      if (activeRun?.status === "COMPLETED") {
        cleanupRef.current?.();
        setActiveRun(null);
        setEvents([]);
        setSseState("idle");
      }
      await loadHistory();
      await refreshGlobalStatus();
      setShowResetDialog(false);
      pushToast({
        tone: "success",
        title: "Workflow History Reset",
        message: res.message
      });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Failed to reset completed workflow history.";
      setResetError(message);
      pushToast({
        tone: "error",
        title: "Reset History Failed",
        message
      });
    } finally {
      setResettingHistory(false);
    }
  };

  const openApprovalReview = async (approvalId: string) => {
    try {
      const detail = await apiClient.getApproval(approvalId);
      setModalApproval(detail);
    } catch (err) {
      pushToast({
        tone: "error",
        title: "Unable to load approval",
        message: err instanceof Error ? err.message : "Unknown error"
      });
    }
  };

  const stage = useMemo(
    () => deriveExecutionStage(activeRun, events),
    [activeRun, events]
  );

  const stageOrder: ExecutionStage[] = [
    "Planning",
    "Reading data",
    "Creating drafts",
    "Awaiting approval",
    "Executing approved actions",
    "Completed"
  ];

  const missingGeminiKey = Boolean(
    integrationsStatus &&
      integrationsStatus.ai_provider === "gemini" &&
      !integrationsStatus.gemini_configured
  );
  const missingGoogleAccount = Boolean(
    integrationsStatus &&
      integrationsStatus.integrations_provider === "google" &&
      !integrationsStatus.account_email
  );
  const executionBlockedByConfig = missingGeminiKey || missingGoogleAccount;

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Left/Main Interactive Column */}
      <div className="space-y-5 lg:col-span-8">
        {executionBlockedByConfig && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
            <div>
              <p className="font-semibold">Workflow execution disabled until setup completes</p>
              <p className="mt-0.5 text-amber-200/80">
                {missingGeminiKey ? "GEMINI_API_KEY is NOT_CONFIGURED. " : ""}
                {missingGoogleAccount
                  ? "Connect your Google Workspace account (or configure Google OAuth) before running real workspace tools."
                  : ""}
              </p>
            </div>
            <Link
              to="/tools"
              className="rounded-lg border border-amber-400/40 bg-[#0B0D12] px-3 py-1.5 font-medium text-amber-200 hover:bg-[#171D2B]"
            >
              Open Integrations
            </Link>
          </div>
        )}
        {/* Command Input Card */}
        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="rounded-2xl border border-[#252C39] bg-[#121722] p-5"
        >
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor="workspace-prompt-input"
              className="flex items-center gap-2 text-sm font-semibold text-white"
            >
              <Sparkles className="h-4 w-4 text-[#7C5CFF]" />
              Natural-Language Workspace Command
            </label>
            <span className="text-[11px] text-slate-400">
              Acting as <strong className="text-slate-200">{currentUser.role}</strong>
            </span>
          </div>

          <textarea
            id="workspace-prompt-input"
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                void handleSubmit();
              }
            }}
            placeholder='e.g. "Check my project tracker, identify delayed tasks, draft an email to the project manager explaining the delays, and schedule a follow-up meeting."'
            className="mt-3 w-full rounded-xl border border-[#252C39] bg-[#0B0D12] px-4 py-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-[#7C5CFF] focus:outline-none"
          />

          {/* Example Prompt Chips */}
          <div className="mt-3 flex flex-wrap gap-2">
            {EXAMPLE_PROMPTS.map((sample, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => setPrompt(sample)}
                className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-left text-[11px] text-slate-300 transition hover:border-[#7C5CFF]/50 hover:text-white"
              >
                Example {idx + 1}: {sample.slice(0, 56)}...
              </button>
            ))}
          </div>

          {submitError && (
            <div className="mt-3">
              <ErrorBanner
                title="Workflow submission failed"
                code={submitError.code}
                message={submitError.message}
              />
            </div>
          )}

          <div className="mt-4 flex items-center justify-between">
            <span className="text-[11px] text-slate-500">
              Press Ctrl+Enter to submit · Sensitive writes pause for HITL approval
            </span>
            <button
              type="submit"
              disabled={submitting || executionBlockedByConfig}
              className="inline-flex items-center gap-2 rounded-lg bg-[#7C5CFF] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#6D4AFF] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Submitting...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  Run Workflow
                </>
              )}
            </button>
          </div>
        </form>

        {/* Active Workflow Execution View */}
        {!activeRun ? (
          <EmptyState
            title="No active workflow selected"
            description="Submit a workspace command above or select a recent run from the history panel to inspect planning steps, live SSE events, and approvals."
          />
        ) : (
          <div className="space-y-5">
            {/* Execution Stage & Status Bar */}
            <div className="rounded-2xl border border-[#252C39] bg-[#121722] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-semibold text-white">
                      Execution Status
                    </h2>
                    <StatusBadge status={activeRun.status} />
                    {stage && <Badge tone="violet">{stage}</Badge>}
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-slate-400">
                    Workflow ID: {activeRun.id}
                  </p>
                </div>
                <div className="flex items-center gap-2 text-[11px] text-slate-400">
                  <Radio
                    className={`h-3.5 w-3.5 ${
                      sseState === "open"
                        ? "text-emerald-400"
                        : sseState === "error"
                          ? "text-rose-400"
                          : "text-slate-500"
                    }`}
                  />
                  <span>SSE: {sseState}</span>
                </div>
              </div>

              {/* Stage Stepper */}
              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                {stageOrder.map((label) => {
                  const active = stage === label;
                  const isFailed = stage === "Failed" && label === "Completed";
                  return (
                    <div
                      key={label}
                      className={`rounded-lg border px-2.5 py-2 text-[11px] font-medium ${
                        active
                          ? "border-[#7C5CFF] bg-[#7C5CFF]/15 text-white"
                          : isFailed
                            ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                            : "border-[#252C39] bg-[#0B0D12] text-slate-400"
                      }`}
                    >
                      {isFailed ? "Failed" : label}
                    </div>
                  );
                })}
              </div>

              {activeRun.error_message && (
                <div className="mt-4">
                  <ErrorBanner
                    title="Workflow Error"
                    message={activeRun.error_message}
                  />
                </div>
              )}
            </div>

            {/* Pending Approvals Banner */}
            {activeRun.pending_approvals.length > 0 && (
              <div className="space-y-3 rounded-2xl border border-amber-500/35 bg-amber-500/10 p-5">
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-5 w-5 text-amber-300" />
                  <h3 className="text-sm font-semibold text-amber-100">
                    Human Approval Required Before Execution
                  </h3>
                </div>
                {activeRun.pending_approvals.map((appr) => (
                  <div
                    key={appr.id}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-amber-500/30 bg-[#0B0D12] p-4 sm:flex-row sm:items-center"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-white">
                          {appr.tool_name}
                        </span>
                        <Badge tone="rose">{appr.risk_level}</Badge>
                        <StatusBadge status={appr.status} />
                      </div>
                      <p className="mt-1 text-xs text-slate-300">
                        {appr.rationale ?? "Sensitive workspace action paused by backend gate."}
                      </p>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        Expires: {new Date(appr.expires_at).toLocaleString()}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void openApprovalReview(appr.id)}
                      className="shrink-0 rounded-lg bg-[#7C5CFF] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-[#6D4AFF]"
                    >
                      Inspect & Decide
                    </button>
                  </div>
                ))}
              </div>
            )}

            {/* Final Agent Summary (only when confirmed by backend) */}
            {activeRun.final_summary &&
              (activeRun.status === "COMPLETED" ||
                activeRun.status === "REJECTED") && (
                <div className="rounded-2xl border border-emerald-500/35 bg-emerald-500/10 p-5">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    <h3 className="text-sm font-semibold text-emerald-100">
                      Final Agent Response
                    </h3>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-slate-100">
                    {activeRun.final_summary}
                  </p>
                </div>
              )}

            {/* Tool & Planning Steps Timeline */}
            <div className="rounded-2xl border border-[#252C39] bg-[#121722] p-5">
              <h3 className="mb-3 text-sm font-semibold text-white">
                Planning & Tool Execution Timeline ({activeRun.steps.length})
              </h3>
              <div className="space-y-2.5">
                {activeRun.steps.map((step) => (
                  <StepRow key={step.id} step={step} />
                ))}
              </div>
            </div>

            {/* Real-Time SSE Event Log */}
            <div className="rounded-2xl border border-[#252C39] bg-[#121722] p-5">
              <h3 className="mb-3 text-sm font-semibold text-white">
                Live Event Stream ({events.length})
              </h3>
              {events.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Listening for workflow SSE events...
                </p>
              ) : (
                <ul className="space-y-1.5 font-mono text-[11px]">
                  {events.map((evt, idx) => (
                    <li
                      key={`${evt.event}-${evt.timestamp}-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2"
                    >
                      <span className="text-[#22D3EE]">{evt.event}</span>
                      <span className="truncate text-slate-300">
                        {JSON.stringify(evt.data)}
                      </span>
                      <span className="text-slate-500">
                        {new Date(evt.timestamp).toLocaleTimeString()}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Right Column: Session Conversation / Run History */}
      <aside className="space-y-4 lg:col-span-4">
        <div className="rounded-2xl border border-[#252C39] bg-[#121722] p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Clock className="h-4 w-4 text-slate-400" />
              <h2 className="text-sm font-semibold text-white">
                Recent Workflow History
              </h2>
            </div>
            <button
              type="button"
              disabled={resettingHistory}
              onClick={() => {
                setResetError(null);
                setShowResetDialog(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#252C39] bg-[#0B0D12] px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-rose-500/40 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Trash2 className="h-3 w-3" />
              {resettingHistory ? "Resetting..." : "Reset History"}
            </button>
          </div>
          {history.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">
              No previous workflow runs found.
            </p>
          ) : (
            <div className="space-y-2">
              {history.map((item) => {
                const selected = activeRun?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setActiveRun(item);
                      attachEventStream(item.id);
                    }}
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      selected
                        ? "border-[#7C5CFF] bg-[#7C5CFF]/15"
                        : "border-[#252C39] bg-[#0B0D12] hover:border-[#343E50]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <StatusBadge status={item.status} />
                      <span className="font-mono text-[10px] text-slate-500">
                        {new Date(item.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-xs text-slate-200">
                      {item.user_prompt}
                    </p>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </aside>

      <ApprovalInspectionModal
        approval={modalApproval}
        open={modalApproval !== null}
        onClose={() => setModalApproval(null)}
        onDecided={async () => {
          if (activeRun) {
            await refreshRun(activeRun.id);
            attachEventStream(activeRun.id);
          }
        }}
      />

      {showResetDialog && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="reset-history-dialog-title"
        >
          <div className="w-full max-w-md rounded-2xl border border-[#252C39] bg-[#121722] p-6 shadow-2xl">
            <h3
              id="reset-history-dialog-title"
              className="text-sm font-semibold text-white"
            >
              Reset History
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-slate-300">
              Are you sure you want to clear all completed workflow history? This action cannot be undone.
            </p>
            {resetError && (
              <div
                role="alert"
                className="mt-3 rounded-lg border border-rose-500/35 bg-rose-500/10 p-2.5 text-xs text-rose-200"
              >
                {resetError}
              </div>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={resettingHistory}
                onClick={() => {
                  setResetError(null);
                  setShowResetDialog(false);
                }}
                className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3.5 py-2 text-xs font-medium text-slate-300 hover:text-white disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={resettingHistory}
                onClick={() => void handleConfirmResetHistory()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {resettingHistory && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Confirm Reset
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
