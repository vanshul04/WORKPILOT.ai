"""Abstract provider interfaces and DTOs for Gmail, Calendar, and Sheets."""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydantic import BaseModel, EmailStr, Field


class TransientProviderError(RuntimeError):
    """Transient integration failure eligible for bounded retry on safe operations."""


class ProviderResourceNotFoundError(LookupError):
    """Raised when a requested spreadsheet, message, or event does not exist."""


class GoogleAPIError(RuntimeError):
    """Raised on upstream Google Workspace API failures."""


class GoogleQuotaExceededError(GoogleAPIError):
    """Raised when Google API quota or rate limits reject a request."""


class InsufficientScopeError(PermissionError):
    """Raised when the connected Google OAuth token lacks required API scopes."""


class EmailMessageSummary(BaseModel):
    """Metadata summary of an email message."""

    message_id: str
    thread_id: str
    sender: str
    recipients: list[str]
    subject: str
    snippet: str
    received_at: str


class EmailMessageDetail(BaseModel):
    """Full email message payload returned by gmail.get_message."""

    message_id: str
    thread_id: str
    sender: str
    recipients: list[str]
    subject: str
    body: str
    received_at: str


class EmailDraftResult(BaseModel):
    """Result returned after creating an email draft."""

    draft_id: str
    to: list[EmailStr]
    subject: str
    status: str = "DRAFT_CREATED"


class EmailSendResult(BaseModel):
    """Result returned after sending an email message."""

    message_id: str
    to: list[EmailStr]
    subject: str
    status: str = "SENT"


class CalendarEvent(BaseModel):
    """Calendar event DTO."""

    event_id: str
    title: str
    start_iso: str
    end_iso: str
    timezone: str = "UTC"
    local_start_iso: str | None = None
    local_end_iso: str | None = None
    attendees: list[str] = Field(default_factory=list)
    description: str = ""
    html_link: str | None = None
    status: str = "CONFIRMED"


class SpreadsheetMetadata(BaseModel):
    """Spreadsheet catalog entry."""

    spreadsheet_id: str
    title: str
    url: str


class SpreadsheetRowsResult(BaseModel):
    """Rows retrieved from a spreadsheet range."""

    spreadsheet_id: str
    range_name: str
    headers: list[str]
    rows: list[list[str]]


class SpreadsheetUpdateResult(BaseModel):
    """Result returned after updating spreadsheet cells."""

    spreadsheet_id: str
    range_name: str
    updated_rows: int
    updated_cells: int
    status: str = "UPDATED"


class GmailProvider(ABC):
    """Abstract interface for Gmail operations."""

    @abstractmethod
    def list_messages(self, *, query: str = "", max_results: int = 10) -> list[EmailMessageSummary]:
        """Search or list recent email messages."""

    @abstractmethod
    def get_message(self, *, message_id: str) -> EmailMessageDetail:
        """Retrieve a single email message by ID."""

    @abstractmethod
    def create_draft(self, *, to: list[str], subject: str, body: str) -> EmailDraftResult:
        """Create a non-sent email draft."""

    @abstractmethod
    def send_message(self, *, to: list[str], subject: str, body: str) -> EmailSendResult:
        """Send an email message (must only be called after backend HITL approval)."""


class CalendarProvider(ABC):
    """Abstract interface for Google Calendar operations."""

    @abstractmethod
    def list_events(self, *, start_iso: str, end_iso: str, max_results: int = 20) -> list[CalendarEvent]:
        """List calendar events within an ISO-8601 time window."""

    @abstractmethod
    def create_event(
        self,
        *,
        title: str,
        start_iso: str,
        end_iso: str,
        attendees: list[str],
        description: str = "",
        timezone: str = "UTC",
        local_start_iso: str | None = None,
        local_end_iso: str | None = None,
    ) -> CalendarEvent:
        """Create a calendar event (must only be called after backend HITL approval)."""


class SheetsProvider(ABC):
    """Abstract interface for Google Sheets operations."""

    @abstractmethod
    def list_spreadsheets(self) -> list[SpreadsheetMetadata]:
        """List available spreadsheets."""

    @abstractmethod
    def get_spreadsheet_rows(self, *, spreadsheet_id: str, range_name: str) -> SpreadsheetRowsResult:
        """Fetch cell values from a spreadsheet range."""

    @abstractmethod
    def update_cells(
        self,
        *,
        spreadsheet_id: str,
        range_name: str,
        values: list[list[str]],
    ) -> SpreadsheetUpdateResult:
        """Update cell values in a spreadsheet range (must only execute after HITL approval)."""


@dataclass(frozen=True)
class WorkspaceProviders:
    """Resolved bundle of workspace integration providers."""

    mode: str
    gmail: GmailProvider
    calendar: CalendarProvider
    sheets: SheetsProvider
