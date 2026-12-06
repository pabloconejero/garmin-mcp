"""Body tools: weight, weight goals, VO2max, fitness age."""

from __future__ import annotations

from typing import Any

from .. import deps
from ..ranges import chunk_ranges, parse_date, resolve_auto_window
from ..shaping import merge_weight_ranges, normalize_response, to_tool_error

# Garmin caps weight-range queries at 364 days.
WEIGHT_RANGE_CAP_DAYS = 364
VO2MAX_RANGE_CAP_DAYS = 364

# Fields kept in each dailyWeightSummaries entry by default; allWeightMetrics
# (the full per-measurement detail) is only included with include_all=True.
_WEIGHT_SUMMARY_KEYS = ("summaryDate", "numOfWeightEntries", "minWeight", "maxWeight", "latestWeight")


def get_weight(
    start_date: str | None = None,
    end_date: str | None = None,
    include_all: bool = False,
) -> dict[str, Any]:
    """Weight/body-composition measurements for a date range (auto-chunked at 364 days).

    Defaults to the last 90 days. Returns merged daily weight summaries (one
    entry per day with summaryDate, numOfWeightEntries, min/max/latest weight,
    plus the overall latest measurement). Set ``include_all=true`` to also keep
    ``allWeightMetrics`` (the full per-measurement detail: BMI, body fat, muscle
    mass, ...) in each daily entry.

    Weights are in **grams** as returned by the API (86000 = 86 kg), regardless
    of the unit configured in the Garmin profile.
    """
    try:
        client = deps.get_client()
        s, e = resolve_auto_window(start_date, end_date, default_days=90)
        chunks = chunk_ranges(s, e, WEIGHT_RANGE_CAP_DAYS)

        parts: list[Any] = []
        for chunk_start, chunk_end in chunks:
            part = deps.call(client.get_weight_measurements, chunk_start, chunk_end)
            if isinstance(part, dict):
                parts.append(part)
        merged = merge_weight_ranges(parts)
        if not include_all:
            merged["dailyWeightSummaries"] = [
                {k: entry[k] for k in _WEIGHT_SUMMARY_KEYS if k in entry}
                for entry in merged["dailyWeightSummaries"]
                if isinstance(entry, dict)
            ]
        merged["range"] = {"startDate": s.isoformat(), "endDate": e.isoformat()}
        return merged
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_weight_goals(
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Effective weight goals for a date range (defaults to the last 90 days)."""
    try:
        client = deps.get_client()
        s, e = resolve_auto_window(start_date, end_date, default_days=90)
        data = deps.call(client.get_effective_weight_goals, s, e)
        return normalize_response(data, label=f"weight goals {s.isoformat()}..{e.isoformat()}")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_fitness_metrics(
    start_date: str | None = None,
    end_date: str | None = None,
    sport: str | None = None,
) -> dict[str, Any]:
    """VO2max (daily) and fitness age for a date range.

    VO2max defaults to the last 90 days and can be filtered by ``sport``
    (comma-separated keys, e.g. "running,cycling"). Fitness age is evaluated
    at ``end_date`` (defaults to today).
    """
    try:
        client = deps.get_client()
        s, e = resolve_auto_window(start_date, end_date, default_days=90)
        sport_filter = [p.strip() for p in sport.split(",") if p.strip()] if sport else None

        result: dict[str, Any] = {"range": {"startDate": s.isoformat(), "endDate": e.isoformat()}}
        errors: dict[str, str] = {}

        try:
            vo2_chunks: list[Any] = []
            for chunk_start, chunk_end in chunk_ranges(s, e, VO2MAX_RANGE_CAP_DAYS):
                part = deps.call(client.get_daily_vo2_max, chunk_start, chunk_end, sport=sport_filter)
                if isinstance(part, list):
                    vo2_chunks.extend(part)
            result["vo2max"] = vo2_chunks
        except Exception as exc:  # noqa: BLE001
            errors["vo2max"] = str(to_tool_error(exc).get("error", exc))

        try:
            result["fitnessAge"] = deps.call(client.get_fitness_age, e)
        except Exception as exc:  # noqa: BLE001
            errors["fitnessAge"] = str(to_tool_error(exc).get("error", exc))

        if errors:
            result["errors"] = errors
        return result
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
