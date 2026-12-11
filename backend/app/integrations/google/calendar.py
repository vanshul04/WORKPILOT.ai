"""Production Google Calendar API provider with strict timezone preservation."""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from googleapiclient.errors import HttpError

from app.core.timezone_utils import normalize_timezone
from app.integrations.base import CalendarEvent, CalendarProvider
from app.integrations.google.base import (
    AccessTokenSupplier,
    build_google_service,
    translate_http_error,
)


def _to_utc_z(dt_str: str, fallback_tz: str = "UTC") -> str:
    if len(dt_str) == 10:  # all-day YYYY-MM-DD
        dt = datetime.fromisoformat(f"{dt_str}T00:00:00").replace(tzinfo=ZoneInfo(fallback_tz))
    else:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(fallback_tz))
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class GoogleCalendarProvider(CalendarProvider):
    """Real Google Calendar API v3 adapter scoped to an authenticated user."""

    def __init__(self, access_token_supplier: AccessTokenSupplier) -> None:
        self._supply_token = access_token_supplier

    def _service(self) -> Any:
        return build_google_service("calendar", "v3", self._supply_token())

    def list_events(self, *, start_iso: str, end_iso: str, max_results: int = 20) -> list[CalendarEvent]:
        service = self._service()
        try:
            response = (
                service.events()
                .list(
                    calendarId="primary",
                    timeMin=_to_utc_z(start_iso),
                    timeMax=_to_utc_z(end_iso),
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=max_results,
                )
                .execute()
            )
            calendar_tz = normalize_timezone(str(response.get("timeZone") or "UTC"))
            events: list[CalendarEvent] = []
            for item in response.get("items") or []:
                start_obj = item.get("start") or {}
                end_obj = item.get("end") or {}
                raw_start = str(start_obj.get("dateTime") or start_obj.get("date") or "")
                raw_end = str(end_obj.get("dateTime") or end_obj.get("date") or "")
                event_tz = normalize_timezone(str(start_obj.get("timeZone") or calendar_tz))
                if not raw_start or not raw_end:
                    continue
                attendees = [
                    str(att["email"])
                    for att in (item.get("attendees") or [])
                    if isinstance(att, dict) and att.get("email")
                ]
                events.append(
                    CalendarEvent(
                        event_id=str(item["id"]),
                        title=str(item.get("summary") or "(Untitled Event)"),
                        start_iso=_to_utc_z(raw_start, event_tz),
                        end_iso=_to_utc_z(raw_end, event_tz),
                        timezone=event_tz,
                        local_start_iso=raw_start,
                        local_end_iso=raw_end,
                        attendees=attendees,
                        description=str(item.get("description") or ""),
                        html_link=item.get("htmlLink"),
                        status=str(item.get("status") or "confirmed").upper(),
                    )
                )
            return events
        except HttpError as exc:
            translate_http_error(exc, service_label="Google Calendar")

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
        tz_iana = normalize_timezone(timezone)
        zone = ZoneInfo(tz_iana)
        start_utc = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(UTC)
        end_utc = datetime.fromisoformat(end_iso.replace("Z", "+00:00")).astimezone(UTC)
        if end_utc <= start_utc:
            raise ValueError("Calendar event end_iso must be strictly after start_iso.")

        resolved_local_start = local_start_iso or start_utc.astimezone(zone).isoformat()
        resolved_local_end = local_end_iso or end_utc.astimezone(zone).isoformat()

        body: dict[str, Any] = {
            "summary": title,
            "description": description,
            "start": {"dateTime": resolved_local_start, "timeZone": tz_iana},
            "end": {"dateTime": resolved_local_end, "timeZone": tz_iana},
        }
        if attendees:
            body["attendees"] = [{"email": addr} for addr in attendees]

        service = self._service()
        try:
            created = (
                service.events()
                .insert(
                    calendarId="primary",
                    body=body,
                    sendUpdates="all" if attendees else "none",
                )
                .execute()
            )
            created_start = created.get("start") or {}
            created_end = created.get("end") or {}
            returned_local_start = str(created_start.get("dateTime") or resolved_local_start)
            returned_local_end = str(created_end.get("dateTime") or resolved_local_end)
            returned_tz = normalize_timezone(str(created_start.get("timeZone") or tz_iana))
            return CalendarEvent(
                event_id=str(created["id"]),
                title=str(created.get("summary") or title),
                start_iso=_to_utc_z(returned_local_start, returned_tz),
                end_iso=_to_utc_z(returned_local_end, returned_tz),
                timezone=returned_tz,
                local_start_iso=returned_local_start,
                local_end_iso=returned_local_end,
                attendees=[
                    str(att["email"])
                    for att in (created.get("attendees") or [])
                    if isinstance(att, dict) and att.get("email")
                ]
                or list(attendees),
                description=str(created.get("description") or description),
                html_link=created.get("htmlLink"),
                status=str(created.get("status") or "confirmed").upper(),
            )
        except HttpError as exc:
            translate_http_error(exc, service_label="Google Calendar")
