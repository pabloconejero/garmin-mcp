"""Nutrition tools."""

from __future__ import annotations

from typing import Any

from .. import deps
from ..ranges import parse_date
from ..shaping import normalize_response, to_tool_error


def get_nutrition(
    date: str | None = None,
    include_goals: bool = False,
    include_media: bool = False,
) -> dict[str, Any]:
    """Food/consumption logs for one date (defaults to today).

    Returns meals, consumed calories/macronutrients, and water intake entries.
    ``include_goals`` adds daily nutrition goals; ``include_media`` adds food
    photos (default false to keep payloads small).
    """
    try:
        client = deps.get_client()
        d = parse_date(date if date is not None and str(date).strip() else "today", field="date")
        params: dict[str, str] = {}
        if include_goals:
            params["includeGoals"] = "true"
        if include_media:
            params["includeMedia"] = "true"
        if params:
            data = deps.call(
                client.get, f"/nutrition-service/food/logs/{d.isoformat()}", params=params
            )
        else:
            data = deps.call(client.get_daily_food_logs, d)
        return normalize_response(data, label=f"nutrition logs for {d.isoformat()}")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
