"""Unit tests for GoogleGmailProvider, GoogleCalendarProvider, and GoogleSheetsProvider."""

import base64
from email.message import EmailMessage
import io
import json
from typing import Any
from unittest.mock import patch

from googleapiclient.errors import HttpError
import pytest

from app.integrations.base import (
    GoogleQuotaExceededError,
    InsufficientScopeError,
    ProviderResourceNotFoundError,
    TransientProviderError,
)
from app.integrations.google import (
    GoogleCalendarProvider,
    GoogleGmailProvider,
    GoogleSheetsProvider,
)


def _http_error(status: int, reason: str, message: str) -> HttpError:
    class _Resp:
        def __init__(self, code: int) -> None:
            self.status = code
            self.reason = reason

    body = json.dumps({"error": {"message": message, "errors": [{"reason": reason}]}}).encode("utf-8")
    return HttpError(_Resp(status), body)


class _Exec:
    def __init__(self, payload: Any = None, exc: Exception | None = None) -> None:
        self._payload = payload
        self._exc = exc

    def execute(self) -> Any:
        if self._exc is not None:
            raise self._exc
        return self._payload


def test_google_gmail_provider_list_get_draft_send() -> None:
    body_b64 = base64.urlsafe_b64encode(b"Delayed task T-101 requires review.").decode("ascii")
    sent_capture: list[str] = []

    class _FakeMessages:
        def list(self, **_kwargs: Any) -> _Exec:
            return _Exec({"messages": [{"id": "msg-real-1"}]})

        def get(self, *, format: str = "full", **_kwargs: Any) -> _Exec:
            if format == "metadata":
                return _Exec(
                    {
                        "id": "msg-real-1",
                        "threadId": "thr-1",
                        "snippet": "Delayed task T-101",
                        "payload": {
                            "headers": [
                                {"name": "From", "value": "pm@example.com"},
                                {"name": "To", "value": "owner@example.com"},
                                {"name": "Subject", "value": "Q4 Launch Update"},
                                {"name": "Date", "value": "Thu, 10 Dec 2026 09:00:00 +0000"},
                            ]
                        },
                    }
                )
            return _Exec(
                {
                    "id": "msg-real-1",
                    "threadId": "thr-1",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "pm@example.com"},
                            {"name": "To", "value": "owner@example.com"},
                            {"name": "Subject", "value": "Q4 Launch Update"},
                            {"name": "Date", "value": "Thu, 10 Dec 2026 09:00:00 +0000"},
                        ],
                        "parts": [
                            {"mimeType": "text/plain", "body": {"data": body_b64}},
                            {
                                "mimeType": "application/pdf",
                                "filename": "report.pdf",
                                "body": {"attachmentId": "att-1"},
                            },
                        ],
                    },
                }
            )

        def send(self, *, body: dict[str, Any], **_kwargs: Any) -> _Exec:
            sent_capture.append(body["raw"])
            return _Exec({"id": "sent-real-99"})

    class _FakeDrafts:
        def create(self, *, body: dict[str, Any], **_kwargs: Any) -> _Exec:
            assert "raw" in body["message"]
            return _Exec({"id": "draft-real-42"})

    class _FakeUsers:
        def messages(self) -> _FakeMessages:
            return _FakeMessages()

        def drafts(self) -> _FakeDrafts:
            return _FakeDrafts()

    fake_service = type("_S", (), {"users": staticmethod(lambda: _FakeUsers())})()
    gmail = GoogleGmailProvider(lambda: "access-token-123")

    with patch("app.integrations.google.gmail.build_google_service", return_value=fake_service):
        msgs = gmail.list_messages(query="is:unread", max_results=5)
        assert len(msgs) == 1
        assert msgs[0].message_id == "msg-real-1"
        assert msgs[0].subject == "Q4 Launch Update"

        detail = gmail.get_message(message_id="msg-real-1")
        assert "Delayed task T-101 requires review." in detail.body
        assert "report.pdf" in detail.body

        draft = gmail.create_draft(to=["pm@example.com"], subject="Delays", body="Tasks T-101 and T-103")
        assert draft.draft_id == "draft-real-42"

        sent = gmail.send_message(to=["pm@example.com"], subject="Delays", body="Tasks T-101 and T-103")
        assert sent.message_id == "sent-real-99"
        assert len(sent_capture) == 1


def test_google_calendar_provider_preserves_ist_timezone_and_maps_errors() -> None:
    inserted_bodies: list[dict[str, Any]] = []

    class _FakeEvents:
        def list(self, **_kwargs: Any) -> _Exec:
            return _Exec(
                {
                    "timeZone": "Asia/Kolkata",
                    "items": [
                        {
                            "id": "cal-real-1",
                            "summary": "Sync",
                            "start": {"dateTime": "2026-12-11T11:00:00+05:30", "timeZone": "Asia/Kolkata"},
                            "end": {"dateTime": "2026-12-11T11:30:00+05:30", "timeZone": "Asia/Kolkata"},
                            "htmlLink": "https://calendar.google.com/event?eid=1",
                            "attendees": [{"email": "pm@example.com"}],
                        }
                    ],
                }
            )

        def insert(self, *, body: dict[str, Any], **_kwargs: Any) -> _Exec:
            inserted_bodies.append(body)
            return _Exec(
                {
                    "id": "cal-real-99",
                    "summary": body["summary"],
                    "start": body["start"],
                    "end": body["end"],
                    "htmlLink": "https://calendar.google.com/event?eid=99",
                    "attendees": [{"email": "pm@example.com"}],
                    "status": "confirmed",
                }
            )

    fake_service = type("_S", (), {"events": staticmethod(lambda: _FakeEvents())})()
    calendar = GoogleCalendarProvider(lambda: "access-token-123")

    with patch("app.integrations.google.calendar.build_google_service", return_value=fake_service):
        listed = calendar.list_events(start_iso="2026-12-11T00:00:00Z", end_iso="2026-12-12T00:00:00Z")
        assert len(listed) == 1
        assert listed[0].start_iso == "2026-12-11T05:30:00Z"
        assert listed[0].timezone == "Asia/Kolkata"
        assert listed[0].html_link == "https://calendar.google.com/event?eid=1"

        created = calendar.create_event(
            title="IST Follow-up",
            start_iso="2026-12-11T05:30:00Z",
            end_iso="2026-12-11T06:00:00Z",
            timezone="Asia/Kolkata",
            local_start_iso="2026-12-11T11:00:00+05:30",
            local_end_iso="2026-12-11T11:30:00+05:30",
            attendees=["pm@example.com"],
        )
        assert created.event_id == "cal-real-99"
        assert created.start_iso == "2026-12-11T05:30:00Z"
        assert inserted_bodies[0]["start"]["dateTime"] == "2026-12-11T11:00:00+05:30"
        assert inserted_bodies[0]["start"]["timeZone"] == "Asia/Kolkata"


def test_google_sheets_provider_reads_updates_and_translates_api_errors() -> None:
    class _FakeFiles:
        def list(self, **_kwargs: Any) -> _Exec:
            return _Exec(
                {
                    "files": [
                        {
                            "id": "real-sheet-123",
                            "name": "Project Tracker",
                            "webViewLink": "https://docs.google.com/spreadsheets/d/real-sheet-123",
                        }
                    ]
                }
            )

    class _FakeValues:
        def get(self, *, spreadsheetId: str, range: str) -> _Exec:
            if range.startswith("Tasks!"):
                return _Exec(exc=_http_error(400, "badRequest", "Unable to parse range: Tasks!A1:F50"))
            return _Exec(
                {
                    "range": "'Sheet1'!A1:E10",
                    "values": [
                        ["Task ID", "Task Name", "Owner", "Due Date", "Status"],
                        ["T-101", "OAuth Threat Model", "Marcus", "2026-12-08", "DELAYED"],
                    ],
                }
            )

        def update(self, **_kwargs: Any) -> _Exec:
            return _Exec(
                {
                    "spreadsheetId": "real-sheet-123",
                    "updatedRange": "'Sheet1'!E2:E2",
                    "updatedRows": 1,
                    "updatedCells": 1,
                }
            )

    class _FakeSpreadsheets:
        def get(self, **_kwargs: Any) -> _Exec:
            return _Exec({"sheets": [{"properties": {"title": "Sheet1"}}]})

        def values(self) -> _FakeValues:
            return _FakeValues()

    drive_svc = type("_D", (), {"files": staticmethod(lambda: _FakeFiles())})()
    sheets_svc = type("_S", (), {"spreadsheets": staticmethod(lambda: _FakeSpreadsheets())})()

    def _builder(name: str, _ver: str, _tok: str) -> Any:
        return drive_svc if name == "drive" else sheets_svc

    sheets = GoogleSheetsProvider(lambda: "token-abc")
    with patch("app.integrations.google.sheets.build_google_service", side_effect=_builder):
        listed = sheets.list_spreadsheets()
        assert listed[0].spreadsheet_id == "real-sheet-123"
        rows = sheets.get_spreadsheet_rows(spreadsheet_id="real-sheet-123", range_name="Tasks!A1:F50")
        assert rows.headers[0] == "Task ID"
        assert rows.rows[0][4] == "DELAYED"
        upd = sheets.update_cells(spreadsheet_id="real-sheet-123", range_name="'Sheet1'!E2:E2", values=[["DONE"]])
        assert upd.updated_cells == 1

    # Verify error translation for scopes / quota / transient / 404
    class _QuotaValues:
        def get(self, **_kwargs: Any) -> _Exec:
            return _Exec(exc=_http_error(403, "quotaExceeded", "Quota exceeded"))

    class _QuotaSpreadsheets:
        def values(self) -> _QuotaValues:
            return _QuotaValues()

    quota_svc = type("_S", (), {"spreadsheets": staticmethod(lambda: _QuotaSpreadsheets())})()
    with patch("app.integrations.google.sheets.build_google_service", return_value=quota_svc):
        with pytest.raises(GoogleQuotaExceededError):
            sheets.get_spreadsheet_rows(spreadsheet_id="s1", range_name="A1:B2")

    class _ScopeValues:
        def get(self, **_kwargs: Any) -> _Exec:
            return _Exec(exc=_http_error(403, "insufficientPermissions", "Insufficient scope"))

    scope_svc = type("_S", (), {"spreadsheets": staticmethod(lambda: type("_X", (), {"values": staticmethod(lambda: _ScopeValues())})())})()
    with patch("app.integrations.google.sheets.build_google_service", return_value=scope_svc):
        with pytest.raises(InsufficientScopeError):
            sheets.get_spreadsheet_rows(spreadsheet_id="s1", range_name="A1:B2")

    class _NotFoundValues:
        def get(self, **_kwargs: Any) -> _Exec:
            return _Exec(exc=_http_error(404, "notFound", "Spreadsheet missing"))

    nf_svc = type("_S", (), {"spreadsheets": staticmethod(lambda: type("_X", (), {"values": staticmethod(lambda: _NotFoundValues())})())})()
    with patch("app.integrations.google.sheets.build_google_service", return_value=nf_svc):
        with pytest.raises(ProviderResourceNotFoundError):
            sheets.get_spreadsheet_rows(spreadsheet_id="missing", range_name="A1:B2")

    class _RateValues:
        def get(self, **_kwargs: Any) -> _Exec:
            return _Exec(exc=_http_error(429, "rateLimitExceeded", "Rate limited"))

    rl_svc = type("_S", (), {"spreadsheets": staticmethod(lambda: type("_X", (), {"values": staticmethod(lambda: _RateValues())})())})()
    with patch("app.integrations.google.sheets.build_google_service", return_value=rl_svc):
        with pytest.raises(TransientProviderError):
            sheets.get_spreadsheet_rows(spreadsheet_id="s1", range_name="A1:B2")
