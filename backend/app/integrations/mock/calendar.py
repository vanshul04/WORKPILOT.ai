"""Deterministic in-memory mock implementation of CalendarProvider."""

from threading import Lock

from app.integrations.base import CalendarEvent, CalendarProvider


class MockCalendarProvider(CalendarProvider):
    """Simulates Google Calendar listing and event creation without OAuth."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._events: list[CalendarEvent] = [
            CalendarEvent(
                event_id="mock-evt-001",
                title="Engineering Daily Standup",
                start_iso="2026-12-11T09:00:00Z",
                end_iso="2026-12-11T09:15:00Z",
                attendees=["alex.chen@workpilot.example", "marcus.lee@workpilot.example"],
                description="Daily sync on Q4 deliverables.",
            ),
            CalendarEvent(
                event_id="mock-evt-002",
                title="Architecture Design Review",
                start_iso="2026-12-11T13:00:00Z",
                end_iso="2026-12-11T14:00:00Z",
                attendees=["elena.vance@workpilot.example", "alex.chen@workpilot.example"],
                description="Review API security boundaries.",
            ),
            CalendarEvent(
                event_id="mock-evt-003",
                title="Q4 Stakeholder Readiness Sync",
                start_iso="2026-12-12T16:00:00Z",
                end_iso="2026-12-12T16:45:00Z",
                attendees=["elena.vance@workpilot.example", "priya.nair@workpilot.example"],
                description="Final go/no-go readiness checklist.",
            ),
        ]

    def list_events(self, *, start_iso: str, end_iso: str, max_results: int = 20) -> list[CalendarEvent]:
        with self._lock:
            filtered = [
                evt
                for evt in self._events
                if evt.end_iso >= start_iso and evt.start_iso <= end_iso
            ]
            return filtered[:max_results]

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
        with self._lock:
            event_id = f"mock-evt-{len(self._events) + 1:03d}"
            event = CalendarEvent(
                event_id=event_id,
                title=title,
                start_iso=start_iso,
                end_iso=end_iso,
                timezone=timezone,
                local_start_iso=local_start_iso,
                local_end_iso=local_end_iso,
                attendees=list(attendees),
                description=description,
            )
            self._events.append(event)
            return event

    @property
    def events(self) -> list[CalendarEvent]:
        """Expose stored mock events for tests."""
        with self._lock:
            return list(self._events)
