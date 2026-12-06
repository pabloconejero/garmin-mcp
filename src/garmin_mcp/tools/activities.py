"""Activity tools: search, detail, workouts, types, file download."""

from __future__ import annotations

import os
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from .. import deps
from ..ranges import resolve_auto_window
from ..shaping import to_tool_error, trim_activity_detail

_SECTION_ALIASES: dict[str, list[str]] = {
    "summary": ["summary"],
    "summary+splits": ["summary", "splits"],
    "summary+metadata": ["summary", "metadata"],
    "summary+splits+metadata": ["summary", "splits", "metadata"],
    "full": ["summary", "splits", "metadata"],
}


def search_activities(
    start_date: str | None = None,
    end_date: str | None = None,
    activity_type: str | None = None,
    activity_sub_type: str | None = None,
    limit: int = 50,
    start: int = 0,
    auto_paginate: bool = False,
    max_activities: int = 500,
) -> dict[str, Any]:
    """Search activities by date range and optional type filters.

    Dates accept YYYY-MM-DD or relative shortcuts (today, yesterday, last_7d,
    last_30d, ...); defaults to the last 90 days. Returns summarized activities
    (id, name, type, start time, distance, duration, calories...). Timestamps
    are user-local time without offset. Use list_activity_types to discover
    valid activity_type / activity_sub_type keys, and get_activity for full
    detail. Set auto_paginate=true to fetch more than one page.
    """
    try:
        client = deps.get_client()
        s, e = resolve_auto_window(start_date, end_date, default_days=90)
        page_limit = max(1, min(int(limit), 100))
        max_activities = max(1, int(max_activities))
        collected: list[Any] = []
        cursor = max(0, int(start))
        truncated = False
        while True:
            page = deps.call(
                client.search_activities,
                start=cursor,
                limit=page_limit,
                start_date=s,
                end_date=e,
                activity_type=activity_type,
                activity_sub_type=activity_sub_type,
            )
            page = page if isinstance(page, list) else ([] if page is None else [page])
            collected.extend(page)
            if not auto_paginate or len(page) < page_limit:
                break
            cursor += page_limit
            if len(collected) >= max_activities:
                truncated = True
                break
        if len(collected) > max_activities:
            collected = collected[:max_activities]
            truncated = True
        return {
            "range": {"startDate": s.isoformat(), "endDate": e.isoformat()},
            "count": len(collected),
            "truncated": truncated,
            "activities": collected,
        }
    except Exception as exc:  # noqa: BLE001 - map everything to a readable error
        return to_tool_error(exc)


def get_activity(activity_id: int, sections: str = "summary") -> dict[str, Any]:
    """Get one activity's details by id.

    Activity detail payloads can be very large, so by default only the summary
    section is returned (identity fields plus the nested ``summaryDTO`` with
    distance in meters, duration in seconds, calories, average/max HR,
    elevation, training effect...). ``sections`` selects extra payload:
    "summary" (default), "summary+splits" (adds ``splitSummaries``),
    "summary+metadata" (adds ``metadataDTO``/``diveInfo``),
    "summary+splits+metadata", or "full" (everything).
    """
    try:
        client = deps.get_client()
        detail = deps.call(client.get_activity, activity_id)
        if detail is None:
            return {"error": f"activity {activity_id} returned no data"}
        section_list = _SECTION_ALIASES.get(str(sections).strip().lower(), ["summary"])
        return trim_activity_detail(detail, section_list)
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def get_activity_workouts(activity_id: int) -> dict[str, Any]:
    """Get the workout steps/intervals inside an activity (e.g. interval workouts).

    Returns the list of workout DTOs with step types, durations, targets.
    """
    try:
        client = deps.get_client()
        data = deps.call(client.get_activity_workouts, activity_id)
        from ..shaping import normalize_response

        return normalize_response(data, label=f"workouts of activity {activity_id}")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def list_activity_types() -> dict[str, Any]:
    """List all Garmin activity types and their sub-types (key + display name).

    Use this to discover valid activity_type and activity_sub_type filter
    values for search_activities.
    """
    try:
        client = deps.get_client()
        data = deps.call(client.get_activity_types)
        from ..shaping import normalize_response

        return normalize_response(data, label="activity types")
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)


def download_activity_file(activity_id: int, dest_dir: str | None = None) -> dict[str, Any]:
    """Download an activity's original file(s) (ZIP with FIT/GPX/TCX) to local disk.

    Saves to ``dest_dir`` (defaults to GARMIN_MCP_DOWNLOAD_DIR or ./garmin_downloads)
    as ``activity_<id>.zip`` and returns the saved path plus the archive's
    contents. The file is never returned inline. Useful for per-second sample
    analysis (HR, pace, power curves) beyond the summary endpoints.
    """
    try:
        client = deps.get_client()
        data = deps.call(client.download_activity, activity_id)
        if not data:
            return {"error": f"no file returned for activity {activity_id}"}
        env_dir = os.environ.get("GARMIN_MCP_DOWNLOAD_DIR")
        target_dir = Path(dest_dir).expanduser() if dest_dir else (
            Path(env_dir).expanduser() if env_dir else Path.cwd() / "garmin_downloads"
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"activity_{activity_id}.zip"
        path.write_bytes(data)
        try:
            with zipfile.ZipFile(BytesIO(data)) as zf:
                contents = zf.namelist()
        except zipfile.BadZipFile:
            contents = []
        return {"saved_to": str(path), "size_bytes": len(data), "contents": contents}
    except Exception as exc:  # noqa: BLE001
        return to_tool_error(exc)
