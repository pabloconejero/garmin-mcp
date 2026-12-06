"""Garmin Connect MCP server — MCP entry point and tool registration."""

from __future__ import annotations

import functools
import os

from mcp.server.mcpserver import MCPServer

from .shaping import strip_none
from .tools import activities, body, nutrition, profile, sleep, wellness, womens_health

INSTRUCTIONS = """\
Garmin Connect data via the Garmin Connect Personal API (read-only).

Authentication: a Personal API key (from connect.garmin.com/app/settings/
personalApiToken) must be available via the GARMIN_PERSONAL_API_KEY env var
(or GARMIN_PERSONAL_API_KEY_FILE pointing at a key file, or the default key
file ~/.config/garmin/connect-personal-api-key). The server exchanges it for
a cached JWT bearer token automatically.

Conventions:
- Dates accept YYYY-MM-DD or relative shortcuts (today, yesterday, last_7d,
  last_30d, last_90d, last_2w, last_<weekday>). Future dates clamp to today.
- All Garmin timestamps are user-local time WITHOUT offset information.
- Distances are in meters, durations in seconds, weights in GRAMS as returned
  by the API (86000 = 86 kg), regardless of the profile's configured unit.
- Responses are compacted: keys with null values are stripped, so absent keys
  mean "no data". Tools return {"error": ...} dicts on failure and
  {"note": ...} when Garmin has no data (204) — both are valid results,
  not crashes.
- Range queries exceeding per-endpoint caps (28/31/364/366 days) are
  auto-chunked and merged transparently.

Start with get_daily_snapshot for a single day, search_activities +
get_activity for exercise, or get_wellness_range for multi-day trends.
"""


def _strip_none_tool(fn):
    """Wrap a tool so its model-facing response contains no null-valued keys."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return strip_none(fn(*args, **kwargs))

    return wrapper


def create_server() -> MCPServer:
    """Build the MCPServer with all tools registered (women's health opt-in)."""
    server = MCPServer(
        name="garmin-connect",
        version="0.1.0",
        instructions=INSTRUCTIONS,
    )

    registered = [
        activities.search_activities,
        activities.get_activity,
        activities.get_activity_workouts,
        activities.list_activity_types,
        activities.download_activity_file,
        sleep.get_sleep,
        wellness.get_daily_snapshot,
        wellness.get_wellness_range,
        wellness.get_heart_rate,
        wellness.get_hrv,
        body.get_weight,
        body.get_weight_goals,
        body.get_fitness_metrics,
        nutrition.get_nutrition,
        profile.get_profile,
    ]

    if os.environ.get("GARMIN_MCP_ENABLE_WOMENS_HEALTH", "").strip().lower() in ("1", "true", "yes"):
        registered.append(womens_health.get_menstrual_cycle)

    for fn in registered:
        server.add_tool(_strip_none_tool(fn))
    return server


server = create_server()


def main() -> None:
    """Console-script entry point: run over stdio."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
