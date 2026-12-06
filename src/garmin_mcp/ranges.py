"""Date parsing, range validation and chunking for Garmin Personal API calls."""

from __future__ import annotations

from datetime import date, datetime, timedelta

# Accepted relative date shortcuts (case-insensitive).
RELATIVE_SHORTCUTS = {
    "today": 0,
    "yesterday": 1,
    "day_before_yesterday": 2,
}

WEEKDAY_SHORTCUTS = {
    "last_monday", "last_tuesday", "last_wednesday", "last_thursday",
    "last_friday", "last_saturday", "last_sunday",
}

_DAY_KEYWORD_RE = r"last_(\d+)d"
_WEEK_KEYWORD_RE = r"last_(\d+)w"
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_date(value: str | date | None, *, field: str = "date", today: date | None = None) -> date:
    """Parse a date argument.

    Accepts ``YYYY-MM-DD`` strings and the relative shortcuts ``today``,
    ``yesterday``, ``day_before_yesterday``, ``last_7d``, ``last_30d``,
    ``last_Nd``, ``last_Nw`` and ``last_<weekday>`` (most recent occurrence).
    Future dates are clamped to today.
    """
    today = today or date.today()
    if isinstance(value, date):
        return min(value, today)
    if value is None:
        raise ValueError(f"{field} is required")
    text = str(value).strip().lower()
    if not text:
        raise ValueError(f"{field} is required")

    if text in RELATIVE_SHORTCUTS:
        return today - timedelta(days=RELATIVE_SHORTCUTS[text])
    if text in WEEKDAY_SHORTCUTS:
        target = _WEEKDAYS.index(text.split("_")[1])
        delta = (today.weekday() - target) % 7
        return today - timedelta(days=delta if delta else 7)

    import re

    match = re.fullmatch(_DAY_KEYWORD_RE, text)
    if match:
        return today - timedelta(days=int(match.group(1)))
    match = re.fullmatch(_WEEK_KEYWORD_RE, text)
    if match:
        return today - timedelta(weeks=int(match.group(1)))

    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(
            f"{field} must be YYYY-MM-DD or a relative shortcut "
            f"(today, yesterday, last_7d, last_30d, last_90d, last_2w, ...), got {value!r}"
        ) from None
    return min(parsed, today)


def normalize_range(
    start: str | date | None,
    end: str | date | None,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Resolve start/end into an inclusive (start, end) pair.

    Defaults: ``end`` defaults to today, ``start`` defaults to ``end``.
    Raises ValueError on start > end.
    """
    today = today or date.today()
    end_date = parse_date(end if end is not None else today, field="end_date", today=today)
    if start is None or str(start).strip() == "":
        return end_date, end_date
    start_date = parse_date(start, field="start_date", today=today)
    if start_date > end_date:
        raise ValueError(
            f"start_date ({start_date.isoformat()}) must be on or before end_date ({end_date.isoformat()})"
        )
    return start_date, end_date


def days_between(start: date, end: date) -> int:
    """Inclusive day count between start and end (>= 1)."""
    return (end - start).days + 1


def chunk_ranges(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
    """Split [start, end] into inclusive sub-ranges of at most ``max_days`` days."""
    if max_days < 1:
        raise ValueError("max_days must be >= 1")
    chunks: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=max_days - 1), end)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def resolve_auto_window(
    start: str | date | None,
    end: str | date | None,
    default_days: int,
    *,
    today: date | None = None,
) -> tuple[date, date]:
    """Resolve a range for tools that default to the last ``default_days`` days.

    If neither date is given, returns (today - (default_days-1), today).
    """
    today = today or date.today()
    if (start is None or str(start).strip() == "") and (end is None or str(end).strip() == ""):
        end_date = parse_date(today, field="end_date", today=today)
        return end_date - timedelta(days=default_days - 1), end_date
    return normalize_range(start, end, today=today)