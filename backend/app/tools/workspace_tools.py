"""Explicitly registered Google Workspace tools (Sheets, Gmail, Calendar)."""

from datetime import UTC, datetime
import re
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.security import RiskLevel, UserRole
from app.core.timezone_utils import normalize_timezone
from app.integrations.base import (
    CalendarEvent,
    EmailMessageDetail,
    EmailMessageSummary,
    SpreadsheetMetadata,
    WorkspaceProviders,
)
from app.tools.base import BaseTool, StrictToolInput, ToolOutput
from app.tools.registry import ToolRegistry

_READ_ROLES = frozenset({UserRole.VIEWER, UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN})
_WRITE_ROLES = frozenset({UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN})
_A1_RANGE_RE = re.compile(
    r"^(?:(?:'[^']+'|[A-Za-z0-9_ ]+)!)?[A-Za-z]{1,3}\d{1,5}(?::[A-Za-z]{1,3}\d{1,5})?$"
)


# ---------------------------------------------------------------------------
# Google Sheets Tools
# ---------------------------------------------------------------------------


class ListSpreadsheetsInput(StrictToolInput):
    """No arguments required to list accessible spreadsheets."""


class ListSpreadsheetsOutput(ToolOutput):
    spreadsheets: list[SpreadsheetMetadata]


class ListSpreadsheetsTool(BaseTool[ListSpreadsheetsInput, ListSpreadsheetsOutput]):
    name = "sheets.list_spreadsheets"
    provider = "sheets"
    description = "List available spreadsheets in the workspace."
    risk_level = RiskLevel.READ
    allowed_roles = _READ_ROLES
    input_schema = ListSpreadsheetsInput
    output_schema = ListSpreadsheetsOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: ListSpreadsheetsInput) -> ListSpreadsheetsOutput:
        return ListSpreadsheetsOutput(spreadsheets=self._providers.sheets.list_spreadsheets())


class GetSpreadsheetRowsInput(StrictToolInput):
    spreadsheet_id: str = Field(min_length=1, max_length=128)
    range_name: str = Field(default="Tasks!A1:F50", min_length=2, max_length=64)

    @field_validator("range_name")
    @classmethod
    def validate_range(cls, value: str) -> str:
        if not _A1_RANGE_RE.match(value):
            raise ValueError("range_name must be valid A1 notation (e.g., 'Tasks!A1:F20').")
        return value


class GetSpreadsheetRowsOutput(ToolOutput):
    spreadsheet_id: str
    range_name: str
    headers: list[str]
    rows: list[list[str]]


class GetSpreadsheetRowsTool(BaseTool[GetSpreadsheetRowsInput, GetSpreadsheetRowsOutput]):
    name = "sheets.get_spreadsheet_rows"
    provider = "sheets"
    description = "Read headers and cell rows from a spreadsheet range."
    risk_level = RiskLevel.READ
    allowed_roles = _READ_ROLES
    input_schema = GetSpreadsheetRowsInput
    output_schema = GetSpreadsheetRowsOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: GetSpreadsheetRowsInput) -> GetSpreadsheetRowsOutput:
        res = self._providers.sheets.get_spreadsheet_rows(
            spreadsheet_id=args.spreadsheet_id,
            range_name=args.range_name,
        )
        return GetSpreadsheetRowsOutput(**res.model_dump())


class UpdateCellsInput(StrictToolInput):
    spreadsheet_id: str = Field(min_length=1, max_length=128)
    range_name: str = Field(min_length=2, max_length=64)
    values: list[list[str]] = Field(min_length=1, max_length=50)

    @field_validator("range_name")
    @classmethod
    def validate_range(cls, value: str) -> str:
        if not _A1_RANGE_RE.match(value):
            raise ValueError("range_name must be valid A1 notation (e.g., 'Tasks!E2:E2').")
        return value

    @field_validator("values")
    @classmethod
    def validate_non_empty_rows(cls, rows: list[list[str]]) -> list[list[str]]:
        if any(len(row) == 0 or len(row) > 26 for row in rows):
            raise ValueError("Each row in values must contain between 1 and 26 cells.")
        return rows


class UpdateCellsOutput(ToolOutput):
    spreadsheet_id: str
    range_name: str
    updated_rows: int
    updated_cells: int
    status: str


class UpdateCellsTool(BaseTool[UpdateCellsInput, UpdateCellsOutput]):
    name = "sheets.update_cells"
    provider = "sheets"
    description = "Update cell values in a spreadsheet range (requires human approval)."
    risk_level = RiskLevel.WRITE_SENSITIVE
    allowed_roles = _WRITE_ROLES
    input_schema = UpdateCellsInput
    output_schema = UpdateCellsOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: UpdateCellsInput) -> UpdateCellsOutput:
        res = self._providers.sheets.update_cells(
            spreadsheet_id=args.spreadsheet_id,
            range_name=args.range_name,
            values=args.values,
        )
        return UpdateCellsOutput(**res.model_dump())


# ---------------------------------------------------------------------------
# Gmail Tools
# ---------------------------------------------------------------------------


class ListMessagesInput(StrictToolInput):
    query: str = Field(default="", max_length=256)
    max_results: int = Field(default=10, ge=1, le=50)


class ListMessagesOutput(ToolOutput):
    messages: list[EmailMessageSummary]


class ListMessagesTool(BaseTool[ListMessagesInput, ListMessagesOutput]):
    name = "gmail.list_messages"
    provider = "gmail"
    description = "Search or list recent email messages in Gmail."
    risk_level = RiskLevel.READ
    allowed_roles = _READ_ROLES
    input_schema = ListMessagesInput
    output_schema = ListMessagesOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: ListMessagesInput) -> ListMessagesOutput:
        return ListMessagesOutput(
            messages=self._providers.gmail.list_messages(query=args.query, max_results=args.max_results)
        )


class GetMessageInput(StrictToolInput):
    message_id: str = Field(min_length=1, max_length=128)


class GetMessageOutput(ToolOutput):
    message: EmailMessageDetail


class GetMessageTool(BaseTool[GetMessageInput, GetMessageOutput]):
    name = "gmail.get_message"
    provider = "gmail"
    description = "Retrieve full content of a specific Gmail message by ID."
    risk_level = RiskLevel.READ
    allowed_roles = _READ_ROLES
    input_schema = GetMessageInput
    output_schema = GetMessageOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: GetMessageInput) -> GetMessageOutput:
        return GetMessageOutput(message=self._providers.gmail.get_message(message_id=args.message_id))


class CreateDraftInput(StrictToolInput):
    to: list[EmailStr] = Field(min_length=1, max_length=20)
    subject: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=10000)


class CreateDraftOutput(ToolOutput):
    draft_id: str
    to: list[EmailStr]
    subject: str
    status: str


class CreateDraftTool(BaseTool[CreateDraftInput, CreateDraftOutput]):
    name = "gmail.create_draft"
    provider = "gmail"
    description = "Create an unsent email draft in Gmail (reversible preparation step)."
    risk_level = RiskLevel.DRAFT
    allowed_roles = _WRITE_ROLES
    input_schema = CreateDraftInput
    output_schema = CreateDraftOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: CreateDraftInput) -> CreateDraftOutput:
        res = self._providers.gmail.create_draft(
            to=[str(addr) for addr in args.to],
            subject=args.subject,
            body=args.body,
        )
        return CreateDraftOutput(**res.model_dump())


class SendMessageInput(StrictToolInput):
    to: list[EmailStr] = Field(min_length=1, max_length=20)
    subject: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=10000)


class SendMessageOutput(ToolOutput):
    message_id: str
    to: list[EmailStr]
    subject: str
    status: str


class SendMessageTool(BaseTool[SendMessageInput, SendMessageOutput]):
    name = "gmail.send_message"
    provider = "gmail"
    description = "Send an email message to recipients (requires human approval)."
    risk_level = RiskLevel.WRITE_SENSITIVE
    allowed_roles = _WRITE_ROLES
    input_schema = SendMessageInput
    output_schema = SendMessageOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: SendMessageInput) -> SendMessageOutput:
        res = self._providers.gmail.send_message(
            to=[str(addr) for addr in args.to],
            subject=args.subject,
            body=args.body,
        )
        return SendMessageOutput(**res.model_dump())


# ---------------------------------------------------------------------------
# Google Calendar Tools
# ---------------------------------------------------------------------------


def _parse_iso_dt(value: str, field_name: str, timezone_name: str | None = None) -> datetime:
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO-8601 datetime string.") from exc
    if parsed.tzinfo is None:
        if timezone_name:
            parsed = parsed.replace(tzinfo=ZoneInfo(normalize_timezone(timezone_name)))
        else:
            raise ValueError(f"{field_name} must include a timezone offset or 'Z'.")
    return parsed


class ListEventsInput(StrictToolInput):
    start_iso: str = Field(default="2026-12-01T00:00:00Z", min_length=10, max_length=64)
    end_iso: str = Field(default="2026-12-31T23:59:59Z", min_length=10, max_length=64)
    max_results: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def validate_window(self) -> "ListEventsInput":
        start_dt = _parse_iso_dt(self.start_iso, "start_iso")
        end_dt = _parse_iso_dt(self.end_iso, "end_iso")
        if end_dt < start_dt:
            raise ValueError("end_iso must not precede start_iso.")
        return self


class ListEventsOutput(ToolOutput):
    events: list[CalendarEvent]


class ListEventsTool(BaseTool[ListEventsInput, ListEventsOutput]):
    name = "calendar.list_events"
    provider = "calendar"
    description = "List upcoming calendar events within a time window."
    risk_level = RiskLevel.READ
    allowed_roles = _READ_ROLES
    input_schema = ListEventsInput
    output_schema = ListEventsOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: ListEventsInput) -> ListEventsOutput:
        return ListEventsOutput(
            events=self._providers.calendar.list_events(
                start_iso=args.start_iso,
                end_iso=args.end_iso,
                max_results=args.max_results,
            )
        )


class CreateEventInput(StrictToolInput):
    title: str = Field(min_length=1, max_length=256)
    start_iso: str = Field(min_length=10, max_length=64)
    end_iso: str = Field(min_length=10, max_length=64)
    timezone: str = Field(default="UTC", min_length=2, max_length=64)
    local_start_iso: str | None = Field(default=None, max_length=64)
    local_end_iso: str | None = Field(default=None, max_length=64)
    attendees: list[EmailStr] = Field(default_factory=list, max_length=30)
    description: str = Field(default="", max_length=4000)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return normalize_timezone(value)

    @model_validator(mode="after")
    def validate_times(self) -> "CreateEventInput":
        tz_iana = normalize_timezone(self.timezone)
        zone = ZoneInfo(tz_iana)
        start_dt = _parse_iso_dt(self.start_iso, "start_iso", tz_iana)
        end_dt = _parse_iso_dt(self.end_iso, "end_iso", tz_iana)
        if end_dt <= start_dt:
            raise ValueError("end_iso must be strictly after start_iso.")

        start_utc = start_dt.astimezone(UTC)
        end_utc = end_dt.astimezone(UTC)
        self.timezone = tz_iana
        self.start_iso = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.end_iso = end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.local_start_iso = start_utc.astimezone(zone).isoformat()
        self.local_end_iso = end_utc.astimezone(zone).isoformat()
        return self


class CreateEventOutput(ToolOutput):
    event_id: str
    title: str
    start_iso: str
    end_iso: str
    timezone: str
    local_start_iso: str | None = None
    local_end_iso: str | None = None
    attendees: list[str]
    description: str
    html_link: str | None = None
    status: str


class CreateEventTool(BaseTool[CreateEventInput, CreateEventOutput]):
    name = "calendar.create_event"
    provider = "calendar"
    description = "Create a calendar meeting event and invite attendees (requires human approval)."
    risk_level = RiskLevel.WRITE_SENSITIVE
    allowed_roles = _WRITE_ROLES
    input_schema = CreateEventInput
    output_schema = CreateEventOutput

    def __init__(self, providers: WorkspaceProviders) -> None:
        self._providers = providers

    def execute(self, args: CreateEventInput) -> CreateEventOutput:
        res = self._providers.calendar.create_event(
            title=args.title,
            start_iso=args.start_iso,
            end_iso=args.end_iso,
            attendees=[str(a) for a in args.attendees],
            description=args.description,
            timezone=args.timezone,
            local_start_iso=args.local_start_iso,
            local_end_iso=args.local_end_iso,
        )
        return CreateEventOutput(**res.model_dump())


def build_default_registry(providers: WorkspaceProviders) -> ToolRegistry:
    """Instantiate ToolRegistry populated with all 9 approved workspace tools."""
    registry = ToolRegistry()
    tools: list[BaseTool[Any, Any]] = [
        ListSpreadsheetsTool(providers),
        GetSpreadsheetRowsTool(providers),
        UpdateCellsTool(providers),
        ListMessagesTool(providers),
        GetMessageTool(providers),
        CreateDraftTool(providers),
        SendMessageTool(providers),
        ListEventsTool(providers),
        CreateEventTool(providers),
    ]
    for tool in tools:
        registry.register(tool)
    return registry
