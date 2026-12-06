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
    Garmin includes goals and food media by default; set ``include_goals`` /
    ``include_media`` to false to strip them from the payload (keeps responses
    small).
    """
    try:
        client = deps.get_client()
        d = parse_date(date if date is not None and str(date).strip() else "today", field="date")
        # The API defaults includeGoals/includeMedia to true, so send the
        # flags explicitly to allow opting out.
        params = {
            "includeGoals": "true" if include_goals else "false",
            "includeMedia": "true" if include_media else "false",
        }
        data = deps.call(
            client.get, f"/nutrition-service/food/logs/{d.isoformat()}", params=params
        )
        return normalize_response(data, label=f"nutrition logs for {d.isoformat()}")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
