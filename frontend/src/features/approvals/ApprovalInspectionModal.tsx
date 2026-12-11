import {
  AlertOctagon,
  Calendar,
  CheckCircle2,
  FileSpreadsheet,
  Mail,
  ShieldAlert,
  X,
  XCircle
} from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorBanner } from "../../components/DataState";
import { JsonInspector } from "../../components/JsonInspector";
import { Badge, StatusBadge } from "../../components/StatusBadge";
import { useWorkPilot } from "../../context/WorkPilotContext";
import { ApiError, apiClient } from "../../services/apiClient";
import type {
  ApprovalDecision,
  ApprovalDecisionResponse,
  ApprovalDetailResponse
} from "../../types/api";

function describeProposedAction(approval: ApprovalDetailResponse): {
  headline: string;
  target: string;
  consequences: string;
} {
  const args = approval.proposed_args;
  if (approval.tool_name === "gmail.send_message") {
    const to = Array.isArray(args.to) ? args.to.join(", ") : "unspecified recipient";
    return {
      headline: `Send email "${String(args.subject ?? "(no subject)")}"`,
      target: to,
      consequences:
        "This transmits an external email immediately via Gmail and cannot be recalled after sending."
    };
  }
  if (approval.tool_name === "calendar.create_event") {
    const attendees = Array.isArray(args.attendees)
      ? args.attendees.join(", ")
      : "no external attendees";
    const tz = args.timezone ? String(args.timezone) : "UTC";
    const localWindow = args.local_start_iso
      ? `${String(args.local_start_iso)} → ${String(args.local_end_iso ?? "")} [${tz}] | `
      : "";
    return {
      headline: `Schedule calendar event "${String(args.title ?? "Untitled Event")}"`,
      target: `${attendees} (${localWindow}UTC: ${String(args.start_iso ?? "")} → ${String(args.end_iso ?? "")})`,
      consequences:
        "This creates a calendar event and dispatches meeting invitations to all listed attendees."
    };
  }
  if (approval.tool_name === "sheets.update_cells") {
    return {
      headline: `Update spreadsheet range ${String(args.range_name ?? "")}`,
      target: `Spreadsheet ${String(args.spreadsheet_id ?? "")}`,
      consequences:
        "This mutates existing cell values in the target Google Sheet."
    };
  }
  return {
    headline: `Execute ${approval.tool_name}`,
    target: "Workspace resource",
    consequences:
      "This is a WRITE_SENSITIVE operation with external or persistent side effects."
  };
}

function ToolIcon({ toolName }: { toolName: string }) {
  if (toolName.startsWith("gmail.")) {
    return <Mail className="h-4 w-4 text-[#22D3EE]" />;
  }
  if (toolName.startsWith("calendar.")) {
    return <Calendar className="h-4 w-4 text-[#7C5CFF]" />;
  }
  return <FileSpreadsheet className="h-4 w-4 text-emerald-400" />;
}

export function ApprovalInspectionModal({
  approval,
  open,
  onClose,
  onDecided
}: {
  approval: ApprovalDetailResponse | null;
  open: boolean;
  onClose: () => void;
  onDecided: (result: ApprovalDecisionResponse) => Promise<void> | void;
}) {
  const { currentUser, pushToast, refreshGlobalStatus } = useWorkPilot();
  const [note, setNote] = useState("");
  const [pendingDecision, setPendingDecision] =
    useState<ApprovalDecision | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(
    null
  );

  useEffect(() => {
    setNote("");
    setPendingDecision(null);
    setSubmitting(false);
    setError(null);
  }, [approval?.id, open]);

  if (!open || !approval) {
    return null;
  }

  const isExpired =
    approval.status === "EXPIRED" ||
    (approval.status === "PENDING" &&
      new Date(approval.expires_at).getTime() <= Date.now());
  const isActionable = approval.status === "PENDING" && !isExpired;
  const info = describeProposedAction(approval);

  const submitDecision = async () => {
    if (!pendingDecision || submitting) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const response = await apiClient.decideApproval(approval.id, {
        decision: pendingDecision,
        note: note.trim() ? note.trim() : null
      });
      pushToast({
        tone: pendingDecision === "APPROVE" ? "success" : "warning",
        title: `Approval ${response.approval.status}`,
        message: `${approval.tool_name} → run status: ${response.run_status}`
      });
      await refreshGlobalStatus();
      await onDecided(response);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 403) {
          setError({
            code: err.code,
            message: `Forbidden (403): Role '${currentUser.role}' cannot approve or reject sensitive requests. Switch to 'approver' or 'admin' to decide.`
          });
        } else if (err.status === 409) {
          setError({
            code: err.code,
            message: `Conflict (409): ${err.message} Refreshing approval state from backend.`
          });
        } else {
          setError({ code: err.code, message: err.message });
        }
      } else {
        setError({
          message:
            err instanceof Error
              ? err.message
              : "Failed to submit approval decision."
        });
      }
      setPendingDecision(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="approval-modal-title"
    >
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#252C39] bg-[#121722] shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-[#252C39] px-6 py-4">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 rounded-lg border border-[#252C39] bg-[#0B0D12] p-2">
              <ToolIcon toolName={approval.tool_name} />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  id="approval-modal-title"
                  className="text-base font-semibold text-white"
                >
                  {info.headline}
                </h2>
                <StatusBadge status={isExpired ? "EXPIRED" : approval.status} />
                <Badge tone="rose">{approval.risk_level}</Badge>
              </div>
              <p className="mt-1 font-mono text-xs text-slate-400">
                Tool: {approval.tool_name} · Approval ID: {approval.id}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close approval modal"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-[#171D2B] hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5 text-xs">
          {error && (
            <ErrorBanner
              title="Approval Decision Blocked"
              code={error.code}
              message={error.message}
            />
          )}

          {isExpired && approval.status === "PENDING" && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-rose-200">
              <AlertOctagon className="h-4 w-4 shrink-0" />
              <span>
                This approval request has passed its expiration timestamp (
                {new Date(approval.expires_at).toLocaleString()}) and can no longer be approved.
              </span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-3.5">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Target / Recipient
              </p>
              <p className="mt-1.5 text-sm font-medium text-slate-100">
                {info.target}
              </p>
            </div>
            <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-3.5">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Workflow & Expiry
              </p>
              <p className="mt-1.5 font-mono text-xs text-slate-200">
                Run: {approval.run_id}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">
                Expires: {new Date(approval.expires_at).toLocaleString()}
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-3.5">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Why the Agent Proposed This Action
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-200">
              {approval.rationale ||
                "Requested as part of the user's workspace workflow plan."}
            </p>
          </div>

          <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-amber-100">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
            <div>
              <p className="font-semibold">Potential Consequences</p>
              <p className="mt-0.5 leading-relaxed text-amber-200/90">
                {info.consequences}
              </p>
            </div>
          </div>

          <JsonInspector
            label="Exact Proposed Arguments (Immutable After Approval)"
            data={approval.proposed_args}
          />

          <div className="rounded-xl border border-[#252C39] bg-[#0B0D12] p-3">
            <p className="text-[11px] font-medium text-slate-400">
              SHA-256 Argument Integrity Hash (verified atomically by backend)
            </p>
            <p className="mt-1 break-all font-mono text-[11px] text-[#22D3EE]">
              {approval.args_hash}
            </p>
          </div>

          {isActionable && (
            <div className="space-y-2">
              <label
                htmlFor="approval-decision-note"
                className="block text-xs font-medium text-slate-300"
              >
                Reviewer Note (Optional, recorded in audit log)
              </label>
              <textarea
                id="approval-decision-note"
                rows={2}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Add verification note or rejection reason..."
                className="w-full rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-[#7C5CFF] focus:outline-none"
              />
            </div>
          )}

          {pendingDecision && isActionable && (
            <div className="rounded-xl border border-[#7C5CFF]/40 bg-[#7C5CFF]/10 p-3.5">
              <p className="text-xs font-semibold text-white">
                Confirm {pendingDecision === "APPROVE" ? "Approval" : "Rejection"}
              </p>
              <p className="mt-1 text-xs text-slate-300">
                {pendingDecision === "APPROVE"
                  ? "Confirming will authorize the backend to consume this single-use approval and execute the operation immediately."
                  : "Confirming rejection will block execution and instruct the workflow to finalize safely."}
              </p>
              <div className="mt-3 flex items-center gap-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitDecision()}
                  className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white transition disabled:opacity-50 ${
                    pendingDecision === "APPROVE"
                      ? "bg-emerald-600 hover:bg-emerald-500"
                      : "bg-rose-600 hover:bg-rose-500"
                  }`}
                >
                  {submitting
                    ? "Submitting..."
                    : `Confirm ${pendingDecision}`}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setPendingDecision(null)}
                  className="rounded-lg border border-[#252C39] bg-[#121722] px-3 py-1.5 text-xs text-slate-300 hover:text-white disabled:opacity-50"
                >
                  Back
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#252C39] bg-[#0B0D12]/60 px-6 py-3.5">
          <span className="text-[11px] text-slate-400">
            Acting as <strong className="text-slate-200">{currentUser.role}</strong>
          </span>

          {isActionable ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={submitting}
                onClick={() => setPendingDecision("REJECT")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
              >
                <XCircle className="h-3.5 w-3.5" />
                Reject
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => setPendingDecision("APPROVE")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#7C5CFF] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#6D4AFF] disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                Approve & Execute
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-[#252C39] bg-[#171D2B] px-4 py-2 text-xs font-medium text-slate-200 hover:text-white"
            >
              Close
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
