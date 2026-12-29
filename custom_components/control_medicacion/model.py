"""Pure validation and scheduling helpers."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re


def positive_decimal(value, *, allow_zero=False):
    """Return a finite decimal, rejecting invalid quantities."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as err:
        raise ValueError("invalid quantity") from err
    if not number.is_finite() or number < 0 or (not allow_zero and not number):
        raise ValueError("invalid quantity")
    return number


def parse_times(value):
    """Parse distinct HH:MM times into a sorted list."""
    parts = [part.strip() for part in value.split(",")]
    if not parts or any(not re.fullmatch(r"\d{2}:\d{2}", p) for p in parts):
        raise ValueError("invalid schedule")
    try:
        times = [time.fromisoformat(part) for part in parts]
    except ValueError as err:
        raise ValueError("invalid schedule") from err
    if len(set(times)) != len(times):
        raise ValueError("duplicate schedule")
    return sorted(times)


def parse_services(value):
    """Validate comma-separated notify services."""
    services = [item.strip() for item in value.split(",") if item.strip()]
    if any(not re.fullmatch(r"notify\.[a-z0-9_]+", item) for item in services):
        raise ValueError("invalid notify service")
    return list(dict.fromkeys(services))


def occurrence_key(day, scheduled_time):
    """Identify a scheduled dose independently of actual intake time."""
    return f"{day.isoformat()}T{scheduled_time.strftime('%H:%M')}"


def next_occurrence(now, times, taken):
    """Find the next unmarked occurrence over the next two days."""
    for offset in range(3):
        day = now.date() + timedelta(days=offset)
        for scheduled_time in times:
            candidate = datetime.combine(day, scheduled_time, tzinfo=now.tzinfo)
            # Round-tripping detects wall times skipped by a DST transition.
            if candidate.astimezone(timezone.utc).astimezone(now.tzinfo).replace(
                tzinfo=None
            ) != candidate.replace(tzinfo=None):
                continue
            if (
                candidate.astimezone(timezone.utc) > now.astimezone(timezone.utc)
                and occurrence_key(day, scheduled_time) not in taken
            ):
                return candidate
    return None


def intake_day(value, today):
    """Only allow marking today's or yesterday's scheduled dose."""
    try:
        day = date.fromisoformat(value) if value else today
    except ValueError as err:
        raise ValueError("invalid date") from err
    if day not in (today, today - timedelta(days=1)):
        raise ValueError("date must be today or yesterday")
    return day
