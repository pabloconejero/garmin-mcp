"""Wellness tools: daily snapshot, ranges for steps/stress/hydration/body
battery/daily summaries, heart rate, HRV."""

from __future__ import annotations

from typing import Any, Callable

from .. import deps
from ..ranges import chunk_ranges, days_between, parse_date, resolve_auto_window
from ..shaping import merge_daily_summaries, normalize_response, to_tool_error

# Per-endpoint range caps (days) enforced by Garmin.
WELLNESS_CAPS: dict[str, int] = {
    "steps": 28,
    "stress": 28,
    "hydration": 31,
    "bodyBattery": 31,
    "dailySummary": 366,
}
ALL_METRICS = list(WELLNESS_CAPS)

# HRV daily-range chunking (no documented cap; stay conservative).
HRV_RANGE_CHUNK_DAYS = 90

# Intraday series excluded from get_daily_snapshot unless include_series=True.
# Each descriptor list travels with its series (useless without the rows).
_INTRADAY_SERIES_KEYS: dict[str, tuple[str, ...]] = {
    "heartRate": ("heartRateValues", "heartRateValueDescriptors"),
    "spo2": (
        "monitoringEnvironmentValues",
        "monitoringEnvironmentValuesDescriptorList",
        "spO2HourlyAverages",
        "spO2HourlyAveragesDescriptorList",
    ),
    "bodyBattery": ("bodyBatteryValuesArray", "bodyBatteryValueDescriptorDTOList"),
}


def _drop_intraday_series(metrics: dict[str, Any]) -> dict[str, Any]:
    """Remove intraday series keys from the fetched snapshot metrics (in place)."""
    for name, keys in _INTRADAY_SERIES_KEYS.items():
        value = metrics.get(name)
        if isinstance(value, dict):
            for key in keys:
                value.pop(key, None)
    return metrics


def _first_item(data: Any) -> Any:
    """For single-day array endpoints, unwrap the first element."""
    if isinstance(data, list):
        return data[0] if data else None
    return data


def _safe(fn: Callable[[], Any]) -> tuple[Any, str | None]:
    """Run a zero-arg fetcher; return (value, None) or (None, error message).

    Fetchers must wrap their own HTTP call in deps.call exactly once; _safe
    only isolates per-metric failures and never calls deps.call itself.
    """
    try:
        return fn(), None
    except Exception as exc:  # noqa: BLE001
        return None, str(to_tool_error(exc).get("error", exc))


def get_daily_snapshot(date: str | None = None, include_series: bool = False) -> dict[str, Any]:
    """Fetch ALL daily wellness metrics for one date as a single JSON object.

    This is the main tool for AI analysis: merges daily summary, sleep, steps,
    stress, Body Battery, heart rate, HRV, SpO2 and hydration into one payload.
    Defaults to today. Dates accept YYYY-MM-DD or relative shortcuts (today,
    yesterday, last_7d...). Individual metric failures are reported inline in
    ``errors`` instead of failing the whole call; metrics Garmin has no data
    for are omitted.

    By default intraday series are excluded to keep the payload small
    (heartRate.heartRateValues, spo2.monitoringEnvironmentValues,
    spo2.spO2HourlyAverages, bodyBattery.bodyBatteryValuesArray and their
    descriptor lists); summary values (max/min/resting/averages) are always
    kept. Pass ``include_series=true`` to get the raw intraday samples too.
    """
    try:
        client = deps.get_client()
        d = parse_date(date if date is not None and str(date).strip() else "today", field="date")
        iso = d.isoformat()

        fetchers: dict[str, Callable[[], Any]] = {
            "dailySummary": lambda: _first_item(
                (deps.call(client.get_daily_summaries, d, d) or {}).get("data")
            ),
            "sleep": lambda: deps.call(client.get_daily_sleep, d),
            "steps": lambda: _first_item(deps.call(client.get_daily_steps, d, d)),
            "stress": lambda: _first_item(deps.call(client.get_daily_stress, d, d)),
            "bodyBattery": lambda: _first_item(deps.call(client.get_daily_body_battery, d, d)),
            "heartRate": lambda: deps.call(client.get_daily_heart_rate, d),
            "hrv": lambda: deps.call(client.get_daily_hrv, d),
            "spo2": lambda: deps.call(client.get_daily_spo2, d),
            "hydration": lambda: _first_item(deps.call(client.get_daily_hydration, d, d)),
        }

        metrics: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for name, fetch in fetchers.items():
            value, error = _safe(fetch)  # fetch is zero-arg; _safe handles exceptions
            if error is not None:
                errors[name] = error
            else:
                metrics[name] = value
        if not include_series:
            _drop_intraday_series(metrics)
        result: dict[str, Any] = {"date": iso, "metrics": metrics}
        if errors:
            result["errors"] = errors
        return result
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_wellness_range(
    start_date: str | None = None,
    end_date: str | None = None,
    metrics: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch daily wellness metrics for a date range (auto-chunked per endpoint cap).

    ``metrics`` is a subset of: steps (28-day cap), stress (28-day cap),
    hydration (31-day cap), bodyBattery (31-day cap), dailySummary (1-year
    cap). Defaults to all of them. Ranges longer than a cap are split into
    multiple requests and merged. Dates default to the last 30 days.
    """
    try:
        client = deps.get_client()
        s, e = resolve_auto_window(start_date, end_date, default_days=30)
        selected = [str(m).strip() for m in (metrics or ALL_METRICS) if str(m).strip()]
        unknown = [m for m in selected if m not in WELLNESS_CAPS]
        if unknown:
            return {
                "error": f"unknown metrics {unknown}; valid: {ALL_METRICS}",
            }

        def _fetch(metric: str, chunk_start, chunk_end) -> Any:
            # Each HTTP request goes through deps.call exactly once here;
            # callers must not wrap _fetch in another deps.call.
            if metric == "steps":
                return deps.call(client.get_daily_steps, chunk_start, chunk_end)
            if metric == "stress":
                return deps.call(client.get_daily_stress, chunk_start, chunk_end)
            if metric == "hydration":
                return deps.call(client.get_daily_hydration, chunk_start, chunk_end)
            if metric == "bodyBattery":
                return deps.call(client.get_daily_body_battery, chunk_start, chunk_end)
            return deps.call(client.get_daily_summaries, chunk_start, chunk_end)

        result: dict[str, Any] = {
            "range": {"startDate": s.isoformat(), "endDate": e.isoformat(), "days": days_between(s, e)},
            "metrics": {},
        }
        errors: dict[str, str] = {}
        for metric in selected:
            chunks = chunk_ranges(s, e, WELLNESS_CAPS[metric])
            try:
                if metric == "dailySummary":
                    parts = [_fetch(metric, cs, ce) for cs, ce in chunks]
                    parts = [p for p in parts if isinstance(p, dict)]
                    result["metrics"][metric] = merge_daily_summaries(parts, s, e)
                else:
                    merged: list[Any] = []
                    for cs, ce in chunks:
                        part = _fetch(metric, cs, ce)
                        if isinstance(part, list):
                            merged.extend(part)
                    result["metrics"][metric] = merged
            except Exception as exc:  # noqa: BLE001
                errors[metric] = str(to_tool_error(exc).get("error", exc))
        if errors:
            result["errors"] = errors
        return result
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_heart_rate(date: str | None = None) -> dict[str, Any]:
    """Heart-rate data for one day (intraday HR samples + summary values).

    Defaults to today. Timestamps are user-local time without offset.
    """
    try:
        client = deps.get_client()
        d = parse_date(date if date is not None and str(date).strip() else "today", field="date")
        data = deps.call(client.get_daily_heart_rate, d)
        return normalize_response(data, label=f"heart rate on {d.isoformat()}")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_hrv(
    date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """HRV (heart rate variability) data.

    Provide ``date`` for one day (HRV chart DTO with nightly readings and
    summary). Or provide ``start_date``/``end_date`` for daily HRV summaries
    (auto-chunked at 90 days). Garmin returns no data (204) on days without an
    HRV measurement; this is reported as a ``note``. Defaults to today.
    """
    try:
        client = deps.get_client()
        if date is not None and str(date).strip():
            d = parse_date(date, field="date")
            data = deps.call(client.get_daily_hrv, d)
            return normalize_response(data, label=f"HRV on {d.isoformat()}")

        s, e = resolve_auto_window(start_date, end_date, default_days=30)
        summaries: list[Any] = []
        for chunk_start, chunk_end in chunk_ranges(s, e, HRV_RANGE_CHUNK_DAYS):
            part = deps.call(client.get_daily_hrv_summaries, chunk_start, chunk_end)
            if isinstance(part, dict):
                entries = part.get("hrvSummaries")
                if isinstance(entries, list):
                    summaries.extend(entries)
        if not summaries:
            return {
                "range": {"startDate": s.isoformat(), "endDate": e.isoformat()},
                "data": None,
                "note": "no HRV data returned for this range",
            }
        return {
            "range": {"startDate": s.isoformat(), "endDate": e.isoformat()},
            "count": len(summaries),
            "hrvSummaries": summaries,
        }
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
