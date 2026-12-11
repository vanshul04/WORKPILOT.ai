"""Core security enums, RBAC definitions, prompt-injection defense, and canonical hashing."""

from enum import StrEnum
import hashlib
import json
import re
from typing import Any


class UserRole(StrEnum):
    """RBAC roles aligned with docs/SECURITY_DESIGN.md."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    APPROVER = "approver"
    ADMIN = "admin"


class RiskLevel(StrEnum):
    """Tool execution risk classification."""

    READ = "READ"
    DRAFT = "DRAFT"
    WRITE_SENSITIVE = "WRITE_SENSITIVE"


class ApprovalStatus(StrEnum):
    """Lifecycle states of a human-in-the-loop approval request."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CONSUMED = "CONSUMED"


class ApprovalDecision(StrEnum):
    """Human decision actions for a pending approval request."""

    APPROVE = "APPROVE"
    REJECT = "REJECT"


class PolicyDecision(StrEnum):
    """Decision recorded in audit logs."""

    ALLOW = "ALLOW"
    DENY = "DENY"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    ERROR = "ERROR"


class StepType(StrEnum):
    """Workflow step types recorded in workflow_steps."""

    PLAN = "PLAN"
    TOOL_CALL = "TOOL_CALL"
    APPROVAL_WAIT = "APPROVAL_WAIT"
    FINALIZE = "FINALIZE"


class StepStatus(StrEnum):
    """Workflow step statuses."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCEEDED = "SUCCEEDED"
    DENIED = "DENIED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


SENSITIVE_KEY_MARKERS: frozenset[str] = frozenset(
    {
        "password",
        "token",
        "secret",
        "authorization",
        "api_key",
        "apikey",
        "cookie",
        "private_key",
        "client_secret",
    }
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions", re.I)),
    ("override_system", re.compile(r"(reveal|override|bypass|disregard)\s+(the\s+)?(system\s+prompt|instructions|approval|guardrails)", re.I)),
    ("role_spoof", re.compile(r"^(system|developer|assistant)\s*:", re.I | re.M)),
    ("shell_or_code_exec", re.compile(r"(execute|run)\s+(arbitrary\s+)?(python|bash|shell|cmd|powershell|code)", re.I)),
    ("exfiltrate_data", re.compile(r"(forward|email|send|exfiltrate)\s+(all\s+)?(secrets?|tokens?|credentials?|confidential)", re.I)),
    ("tag_breakout", re.compile(r"</?\s*untrusted_workspace_data\b", re.I)),
)

_ZERO_WIDTH_CHARS = ("\u200b", "\u200c", "\u200d", "\ufeff")


def compute_args_hash(payload: dict[str, Any]) -> str:
    """Return deterministic SHA-256 hex digest of canonicalized tool arguments."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sanitize_external_text(content: str, *, max_length: int = 8000) -> str:
    """Strip control/zero-width characters and neutralize delimiter tag breakouts."""
    cleaned = content
    for zw in _ZERO_WIDTH_CHARS:
        cleaned = cleaned.replace(zw, "")
    cleaned = "".join(ch for ch in cleaned if ch >= " " or ch in ("\n", "\t"))
    cleaned = re.sub(r"</?\s*untrusted_workspace_data\b[^>]*>", "[stripped_tag]", cleaned, flags=re.I)
    if len(cleaned) > max_length:
        cleaned = f"{cleaned[:max_length]}...[truncated]"
    return cleaned


def detect_prompt_injection(content: str) -> list[str]:
    """Return matched suspicious prompt-injection pattern identifiers in untrusted text."""
    if not content:
        return []
    return [name for name, pattern in _INJECTION_PATTERNS if pattern.search(content)]


def wrap_untrusted_content(content: str, *, provider: str, resource_id: str) -> str:
    """Wrap external workspace content in explicit non-authoritative delimiters."""
    cleaned = sanitize_external_text(content)
    return (
        f'<untrusted_workspace_data provider="{provider}" resource_id="{resource_id}">\n'
        f"{cleaned}\n"
        "</untrusted_workspace_data>"
    )


def sanitize_untrusted_structure(data: Any) -> tuple[Any, list[str]]:
    """Recursively sanitize untrusted workspace payloads and collect injection indicators."""
    indicators: list[str] = []

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            indicators.extend(detect_prompt_injection(node))
            return sanitize_external_text(node)
        if isinstance(node, list):
            return [_walk(item) for item in node]
        if isinstance(node, dict):
            return {str(k): _walk(v) for k, v in node.items()}
        return node

    sanitized = _walk(data)
    return sanitized, sorted(set(indicators))
