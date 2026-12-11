"""Deterministic intent classification and capability-based tool selection policy."""

from enum import StrEnum
import re
from typing import Any

from pydantic import BaseModel, Field


class IntentCategory(StrEnum):
    """Canonical workspace intent classifications."""

    READ_EMAILS = "READ_EMAILS"
    READ_CALENDAR = "READ_CALENDAR"
    READ_SPREADSHEETS = "READ_SPREADSHEETS"
    UPDATE_SPREADSHEET = "UPDATE_SPREADSHEET"
    CREATE_EMAIL_DRAFT = "CREATE_EMAIL_DRAFT"
    SEND_EMAIL = "SEND_EMAIL"
    CREATE_CALENDAR_EVENT = "CREATE_CALENDAR_EVENT"
    MULTI_STEP_WORKFLOW = "MULTI_STEP_WORKFLOW"


class IntentPolicyViolationError(PermissionError):
    """Raised when an LLM proposes a tool disallowed by the classified user intent."""


# Explicit mapping from classified intent to permitted registered tools.
INTENT_TOOL_ALLOWLIST: dict[IntentCategory, frozenset[str]] = {
    IntentCategory.READ_EMAILS: frozenset({"gmail.list_messages", "gmail.get_message"}),
    IntentCategory.READ_CALENDAR: frozenset({"calendar.list_events"}),
    IntentCategory.READ_SPREADSHEETS: frozenset(
        {"sheets.list_spreadsheets", "sheets.get_spreadsheet_rows"}
    ),
    IntentCategory.UPDATE_SPREADSHEET: frozenset(
        {"sheets.list_spreadsheets", "sheets.get_spreadsheet_rows", "sheets.update_cells"}
    ),
    IntentCategory.CREATE_EMAIL_DRAFT: frozenset({"gmail.create_draft"}),
    IntentCategory.SEND_EMAIL: frozenset({"gmail.send_message"}),
    IntentCategory.CREATE_CALENDAR_EVENT: frozenset({"calendar.create_event"}),
}

_WRITE_INTENTS: frozenset[IntentCategory] = frozenset(
    {
        IntentCategory.UPDATE_SPREADSHEET,
        IntentCategory.SEND_EMAIL,
        IntentCategory.CREATE_CALENDAR_EVENT,
    }
)

_EMAIL_NOUN = re.compile(r"\b(e-?mails?|inbox|messages?|gmail|mail)\b", re.I)
_SHEET_NOUN = re.compile(r"\b(spreadsheets?|sheets?|trackers?|tasks?|cells?|rows?)\b", re.I)
_CALENDAR_NOUN = re.compile(r"\b(calendars?|meetings?|events?|schedule|agenda|invites?|sync|follow-?ups?)\b", re.I)

_READ_EMAIL_PHRASE = re.compile(
    r"\b(?:list|read|check|show|get|find|fetch|search|view|summariz\w*|review|inspect)\s+"
    r"(?:\w+\s+){0,3}(?:e-?mails?|inbox|messages?|gmail)\b"
    r"|\b(?:e-?mails?|inbox|messages?)\b[^\n.?!]{0,40}\b(?:summariz\w*|subjects?|action\s+items?)\b",
    re.I,
)
_READ_CALENDAR_PHRASE = re.compile(
    r"\b(?:list|check|show|get|view|inspect|review|what(?:'s|\s+is))\s+"
    r"(?:\w+\s+){0,3}(?:calendars?|meetings?|events?|schedule|agenda|availability)\b"
    r"|\b(?:upcoming|free)\s+(?:calendars?|meetings?|events?|slots?)\b",
    re.I,
)
_READ_SHEET_PHRASE = re.compile(
    r"\b(?:list|read|check|show|get|inspect|review|identify|find|view)\s+"
    r"(?:\w+\s+){0,3}(?:spreadsheets?|sheets?|trackers?|tasks?|rows?|delayed)\b"
    r"|\b(?:spreadsheets?|sheets?|trackers?)\b",
    re.I,
)

_READ_VERB = re.compile(
    r"\b(list|read|check|show|get|find|fetch|summariz\w*|summary|review|inspect|identify|search|view|what|which)\b",
    re.I,
)
_DRAFT_VERB = re.compile(
    r"\b(draft|compose\s+(?:a\s+)?draft|prepare\s+(?:a\s+)?draft|write\s+(?:a\s+)?draft)\b",
    re.I,
)
_SEND_VERB = re.compile(r"\b(send|deliver|dispatch|forward)\b", re.I)
_SCHEDULE_VERB = re.compile(
    r"\b(schedule|book|arrange|set\s+up|create\s+(?:a\s+)?(?:calendar\s+)?(?:event|meeting|invite))\b",
    re.I,
)
_UPDATE_VERB = re.compile(r"\b(update|modify|edit|change|set|write)\b", re.I)


class IntentClassificationResult(BaseModel):
    """Structured intent classification output."""

    primary_intent: IntentCategory
    detected_intents: list[IntentCategory] = Field(default_factory=list)
    workspace_domains: list[str] = Field(default_factory=list)
    requires_external_writes: bool = False
    is_ambiguous: bool = False


class IntentClassifier:
    """Deterministic action-verb + target-domain classifier (never infers write permission from read verbs)."""

    @classmethod
    def classify(cls, user_prompt: str) -> IntentClassificationResult:
        text = user_prompt.strip()
        detected: list[IntentCategory] = []

        has_email = bool(_EMAIL_NOUN.search(text))
        has_sheet = bool(_SHEET_NOUN.search(text))
        has_calendar = bool(_CALENDAR_NOUN.search(text))

        has_read_email = bool(_READ_EMAIL_PHRASE.search(text))
        has_read_calendar = bool(_READ_CALENDAR_PHRASE.search(text))
        has_read_sheet = bool(_READ_SHEET_PHRASE.search(text))
        has_read = bool(_READ_VERB.search(text))
        has_draft = bool(_DRAFT_VERB.search(text))
        has_send = bool(_SEND_VERB.search(text))
        has_schedule = bool(_SCHEDULE_VERB.search(text))
        has_update = bool(_UPDATE_VERB.search(text))

        # 1. Spreadsheets: read vs explicit update
        if has_sheet and (has_read_sheet or has_update):
            detected.append(IntentCategory.READ_SPREADSHEETS)
            if has_update and re.search(r"\b(cell|row|status|value|sheet|spreadsheet|tracker|task)\b", text, re.I):
                detected.append(IntentCategory.UPDATE_SPREADSHEET)

        # 2. Email: phrase-scoped read vs explicit draft vs explicit send
        if has_email:
            if has_read_email:
                detected.append(IntentCategory.READ_EMAILS)
            if has_draft:
                detected.append(IntentCategory.CREATE_EMAIL_DRAFT)
            if has_send:
                detected.append(IntentCategory.SEND_EMAIL)
            if not has_read_email and not has_draft and not has_send and has_read:
                detected.append(IntentCategory.READ_EMAILS)

        # 3. Calendar: phrase-scoped read vs explicit create/schedule
        if has_calendar:
            if has_read_calendar:
                detected.append(IntentCategory.READ_CALENDAR)
            if has_schedule:
                detected.append(IntentCategory.CREATE_CALENDAR_EVENT)
            if not has_read_calendar and not has_schedule and has_read:
                detected.append(IntentCategory.READ_CALENDAR)

        # Deduplicate preserving order
        ordered = list(dict.fromkeys(detected))
        is_ambiguous = False

        # Ambiguous / underspecified prompt -> safe read-only default, NEVER write
        if not ordered:
            is_ambiguous = True
            ordered = [
                IntentCategory.READ_SPREADSHEETS,
                IntentCategory.READ_EMAILS,
                IntentCategory.READ_CALENDAR,
            ]

        domains: list[str] = []
        for item in ordered:
            if item in (IntentCategory.READ_SPREADSHEETS, IntentCategory.UPDATE_SPREADSHEET):
                if "sheets" not in domains:
                    domains.append("sheets")
            if item in (IntentCategory.READ_EMAILS, IntentCategory.CREATE_EMAIL_DRAFT, IntentCategory.SEND_EMAIL):
                if "gmail" not in domains:
                    domains.append("gmail")
            if item in (IntentCategory.READ_CALENDAR, IntentCategory.CREATE_CALENDAR_EVENT):
                if "calendar" not in domains:
                    domains.append("calendar")

        primary = IntentCategory.MULTI_STEP_WORKFLOW if len(ordered) > 1 else ordered[0]
        requires_writes = any(item in _WRITE_INTENTS for item in ordered)

        return IntentClassificationResult(
            primary_intent=primary,
            detected_intents=ordered,
            workspace_domains=domains,
            requires_external_writes=requires_writes,
            is_ambiguous=is_ambiguous,
        )


class IntentToolPolicy:
    """Deterministic policy filter preventing unauthorized write/draft tool calls on read-only intents."""

    @staticmethod
    def allowed_tools_for(
        detected_intents: list[IntentCategory],
        available_tools: list[dict[str, Any]],
    ) -> set[str]:
        registered_names = {str(t["name"]) for t in available_tools}
        allowed: set[str] = set()
        for intent in detected_intents:
            allowed.update(INTENT_TOOL_ALLOWLIST.get(intent, frozenset()))
        return allowed & registered_names if registered_names else allowed

    @staticmethod
    def filter_available_tools(
        detected_intents: list[IntentCategory],
        available_tools: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Filter tool metadata passed to an LLM according to classified intent."""
        allowed = IntentToolPolicy.allowed_tools_for(detected_intents, available_tools)
        return [t for t in available_tools if t.get("name") in allowed]

    @staticmethod
    def validate_tool_selection(
        *,
        detected_intents: list[IntentCategory],
        tool_name: str,
        available_tools: list[dict[str, Any]],
    ) -> None:
        """Raise IntentPolicyViolationError if tool_name violates the classified user intent."""
        tool_meta = next((t for t in available_tools if t.get("name") == tool_name), None)
        if tool_meta is None:
            # Let ToolRegistry / ToolExecutionEngine handle unknown tools as TOOL_BLOCKED_UNKNOWN
            return

        allowed = IntentToolPolicy.allowed_tools_for(detected_intents, available_tools)
        if tool_name not in allowed:
            risk = str(tool_meta.get("risk_level", "UNKNOWN"))
            raise IntentPolicyViolationError(
                f"Tool '{tool_name}' (risk={risk}) is outside the user's classified intent "
                f"{[i.value for i in detected_intents]}."
            )
