import type { ReactNode } from "react";

type BadgeTone =
  | "neutral"
  | "violet"
  | "cyan"
  | "emerald"
  | "amber"
  | "rose";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "border-[#252C39] bg-[#171D2B] text-slate-300",
  violet: "border-[#7C5CFF]/40 bg-[#7C5CFF]/15 text-[#B4A3FF]",
  cyan: "border-[#22D3EE]/35 bg-[#22D3EE]/10 text-[#67E8F9]",
  emerald: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  amber: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  rose: "border-rose-500/35 bg-rose-500/10 text-rose-300"
};

export function Badge({
  tone = "neutral",
  children,
  className = ""
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium tracking-wide ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function statusTone(status: string): BadgeTone {
  switch (status.toUpperCase()) {
    case "COMPLETED":
    case "SUCCEEDED":
    case "APPROVED":
    case "CONSUMED":
    case "CONNECTED":
    case "ALLOW":
    case "OK":
      return "emerald";
    case "WAITING_APPROVAL":
    case "PENDING":
    case "DRAFT":
    case "REQUIRE_APPROVAL":
    case "REQUIRES_OAUTH":
    case "NOT_CONFIGURED":
    case "INSUFFICIENT_SCOPES":
      return "amber";
    case "RUNNING":
    case "PLAN":
    case "TOOL_CALL":
    case "READ":
      return "cyan";
    case "FAILED":
    case "REJECTED":
    case "DENIED":
    case "DENY":
    case "ERROR":
    case "EXPIRED":
    case "WRITE_SENSITIVE":
      return "rose";
    case "DISCONNECTED":
    case "CANCELLED":
    default:
      return "neutral";
  }
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{status}</Badge>;
}

export function RoleBadge({ role }: { role: string }) {
  const tone: BadgeTone =
    role === "admin"
      ? "violet"
      : role === "approver"
        ? "cyan"
        : role === "operator"
          ? "emerald"
          : "neutral";
  return <Badge tone={tone}>{role.toUpperCase()}</Badge>;
}
