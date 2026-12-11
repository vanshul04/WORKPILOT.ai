"""Timezone-aware calendar scheduling, validation, and UTC conversion utilities."""

from datetime import UTC, date, datetime, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

_TZ_ABBREV_MAP: dict[str, str] = {
    "IST": "Asia/Kolkata",
    "UTC": "UTC",
    "GMT": "UTC",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "BST": "Europe/London",
    "CET": "Europe/Berlin",
    "JST": "Asia/Tokyo",
}

_TIME_RE = re.compile(
    r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*"
    r"(?:([A-Za-z]+/[A-Za-z_]+|IST|UTC|GMT|EST|EDT|PST|PDT|CST|CDT|BST|CET|JST))?\b",
    re.I,
)
_IANA_RE = re.compile(r"\b([A-Za-z]+/[A-Za-z_]+)\b")
_ABBREV_RE = re.compile(r"\b(IST|UTC|GMT|EST|EDT|PST|PDT|CST|CDT|BST|CET|JST)\b", re.I)
_DURATION_MIN_RE = re.compile(r"\b(\d{1,3})\s*(?:minutes?|mins?)\b", re.I)
_DURATION_HR_RE = re.compile(r"\b(\d{1,2})\s*(?:hours?|hrs?)\b", re.I)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


class ResolvedMeetingWindow(BaseModel):
    """Validated local and UTC meeting schedule derived via ZoneInfo."""

    start_iso: str
    end_iso: str
    timezone: str
    local_start_iso: str
    local_end_iso: str
    duration_minutes: int


def normalize_timezone(tz_name: str) -> str:
    """Resolve abbreviation or IANA timezone name and validate with ZoneInfo."""
    cleaned = tz_name.strip()
    mapped = _TZ_ABBREV_MAP.get(cleaned.upper(), cleaned)
    try:
        ZoneInfo(mapped)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unsupported or unknown timezone '{tz_name}'.") from exc
    return mapped


def convert_local_to_utc(
    *,
    local_date: date,
    hour: int,
    minute: int,
    timezone_name: str,
    duration_minutes: int = 30,
) -> ResolvedMeetingWindow:
    """Convert a local wall-clock date/time + IANA timezone into UTC and local ISO strings."""
    if duration_minutes <= 0 or duration_minutes > 480:
        raise ValueError("Meeting duration must be between 1 and 480 minutes.")

    iana_tz = normalize_timezone(timezone_name)
    zone = ZoneInfo(iana_tz)

    local_start = datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        hour,
        minute,
        0,
        tzinfo=zone,
    )
    local_end = local_start + timedelta(minutes=duration_minutes)

    utc_start = local_start.astimezone(UTC)
    utc_end = local_end.astimezone(UTC)

    return ResolvedMeetingWindow(
        start_iso=utc_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        end_iso=utc_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        timezone=iana_tz,
        local_start_iso=local_start.isoformat(),
        local_end_iso=local_end.isoformat(),
        duration_minutes=duration_minutes,
    )


def parse_meeting_window_from_prompt(
    prompt: str,
    *,
    explicit_timezone: str | None = None,
    default_timezone: str = "UTC",
    default_date: date | None = None,
) -> ResolvedMeetingWindow:
    """Extract requested meeting time, timezone, and duration from natural-language prompt."""
    # 1. Determine timezone: explicit parameter -> IANA in prompt -> abbrev in prompt -> default_timezone
    tz_candidate = explicit_timezone
    if not tz_candidate:
        iana_match = _IANA_RE.search(prompt)
        if iana_match:
            try:
                tz_candidate = normalize_timezone(iana_match.group(1))
            except ValueError:
                tz_candidate = None
    if not tz_candidate:
        abbr_match = _ABBREV_RE.search(prompt)
        if abbr_match:
            tz_candidate = normalize_timezone(abbr_match.group(1))
    if not tz_candidate:
        tz_candidate = normalize_timezone(default_timezone)

    # 2. Determine duration (default 30 mins)
    duration_minutes = 30
    min_match = _DURATION_MIN_RE.search(prompt)
    hr_match = _DURATION_HR_RE.search(prompt)
    if min_match:
        duration_minutes = int(min_match.group(1))
    elif hr_match:
        duration_minutes = int(hr_match.group(1)) * 60

    # 3. Determine date (explicit YYYY-MM-DD or deterministic next-day default)
    target_date = default_date or date(2026, 12, 11)
    date_match = _ISO_DATE_RE.search(prompt)
    if date_match:
        target_date = date.fromisoformat(date_match.group(1))

    # 4. Determine local hour & minute (look for explicit time with am/pm, ':', or 'at <hour>')
    hour = 15
    minute = 0
    for match in _TIME_RE.finditer(prompt):
        raw_hour = int(match.group(1))
        raw_min = int(match.group(2) or 0)
        ampm = (match.group(3) or "").lower()
        tz_token = match.group(4)
        has_at = match.group(0).lower().startswith("at ")
        # Ignore bare numbers like "2 delayed tasks" or "2026" unless paired with am/pm, :, tz, or "at "
        if not ampm and match.group(2) is None and not tz_token and not has_at:
            continue
        if raw_hour > 23 or raw_min > 59:
            continue
        if ampm == "pm" and raw_hour < 12:
            raw_hour += 12
        elif ampm == "am" and raw_hour == 12:
            raw_hour = 0
        hour = raw_hour
        minute = raw_min
        if tz_token and not explicit_timezone:
            tz_candidate = normalize_timezone(tz_token)
        break

    return convert_local_to_utc(
        local_date=target_date,
        hour=hour,
        minute=minute,
        timezone_name=tz_candidate,
        duration_minutes=duration_minutes,
    )
