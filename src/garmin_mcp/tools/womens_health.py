"""Women's Health tools (opt-in via GARMIN_MCP_ENABLE_WOMENS_HEALTH=true)."""

from __future__ import annotations

from datetime import date as _date
from typing import Any

from .. import deps
from ..ranges import parse_date
from ..shaping import normalize_response, to_tool_error


def get_menstrual_cycle(
    date: str | None = None,
    include_day_view: bool = False,
) -> dict[str, Any]:
    """Menstrual cycle summary (and optionally day view) for a date.

    Privacy-sensitive: only registered when GARMIN_MCP_ENABLE_WOMENS_HEALTH=true.
    Defaults to today. The summary covers cycle phase, period predictions and
    symptoms; the day view adds per-day details.
    """
    try:
        client = deps.get_client()
        d = parse_date(date if date is not None and str(date).strip() else "today", field="date")
        result: dict[str, Any] = {"date": d.isoformat()}
        result["summary"] = deps.call(client.get_menstrual_cycle_summary, d)
        if include_day_view:
            result["dayView"] = deps.call(
                client.get_menstrual_cycle_day_view, d, _date.today()
            )
        return result
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
