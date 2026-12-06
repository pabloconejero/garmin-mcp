"""Sleep tools."""

from __future__ import annotations

from typing import Any

from .. import deps
from ..ranges import chunk_ranges, parse_date, resolve_auto_window
from ..shaping import normalize_response, to_tool_error

# Garmin caps sleep-summary range queries at 31 days.
SLEEP_RANGE_CAP_DAYS = 31


def get_sleep(
    date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Sleep data for one day or a date range.

    Provide ``date`` for a single day (full DailySleepDTO: sleep stages in
    seconds, SpO2, respiration, sleep score, sleep window timestamps in
    user-local time). Or provide ``start_date``/``end_date`` for daily sleep
    summaries (auto-chunked at 31 days; defaults to the last 7 days).
    Timestamps are user-local time without offset.
    """
    try:
        client = deps.get_client()
        if date is not None and str(date).strip():
            d = parse_date(date, field="date")
            data = deps.call(client.get_daily_sleep, d)
            return normalize_response(data, label=f"sleep on {d.isoformat()}")

        s, e = resolve_auto_window(start_date, end_date, default_days=7)
        summaries: list[Any] = []
        for chunk_start, chunk_end in chunk_ranges(s, e, SLEEP_RANGE_CAP_DAYS):
            part = deps.call(client.get_daily_sleep_summaries, chunk_start, chunk_end)
            if isinstance(part, list):
                summaries.extend(part)
        return {
            "range": {"startDate": s.isoformat(), "endDate": e.isoformat()},
            "count": len(summaries),
            "sleepSummaries": summaries,
        }
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
