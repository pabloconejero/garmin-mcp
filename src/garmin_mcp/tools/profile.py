"""User profile tools."""

from __future__ import annotations

from typing import Any

from .. import deps
from ..shaping import to_tool_error


def get_profile() -> dict[str, Any]:
    """User profile settings plus configured heart-rate zones.

    Includes profile identity, sport settings, units, HR zone configuration
    (based on user's age/resting HR or measured values).
    """
    try:
        client = deps.get_client()
        result: dict[str, Any] = {}
        errors: dict[str, str] = {}
        try:
            result["settings"] = deps.call(client.get_user_profile_settings)
        except Exception as exc:  # noqa: BLE001
            errors["settings"] = str(to_tool_error(exc).get("error", exc))
        try:
            result["heartRateZones"] = deps.call(client.get_heart_rate_zones)
        except Exception as exc:  # noqa: BLE001
            errors["heartRateZones"] = str(to_tool_error(exc).get("error", exc))
        if errors:
            result["errors"] = errors
        return result
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
