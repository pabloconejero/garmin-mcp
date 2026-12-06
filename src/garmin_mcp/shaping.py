"""Response normalization: empty results, chunk merging, activity trimming, errors."""

from __future__ import annotations

from typing import Any

# Top-level keys of the ActivitySummaryDTO returned by
# /activity-service/activity/{id} that identify the activity itself. The
# measurements live in the nested summaryDTO (passed through in full).
_ACTIVITY_IDENTITY_KEYS = [
    "activityId",
    "activityName",
    "activityUUID",
    "description",
    "activityTypeDTO",
    "eventTypeDTO",
    "parentId",
    "parentName",
    "isMultiSportParent",
    "locationName",
    "userProfileId",
]

_ACTIVITY_DETAIL_SECTIONS: dict[str, list[str]] = {
    "summary": _ACTIVITY_IDENTITY_KEYS + ["summaryDTO"],
    "splits": ["splitSummaries"],
    "metadata": ["metadataDTO", "diveInfo"],
}


class ApiError(Exception):
    """A readable, model-facing API/tool error."""


def strip_none(obj: Any) -> Any:
    """Recursively drop dict keys whose value is None.

    Garmin payloads are full of null fields that carry no information for the
    consuming model. Lists are traversed element-wise; everything else (including
    falsy non-None values like 0, False, "" and []) passes through unchanged.
    """
    if isinstance(obj, dict):
        return {k: strip_none(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [strip_none(v) for v in obj]
    return obj


def normalize_response(data: Any, *, label: str = "response") -> Any:
    """Turn Garmin's empty (204) responses into an explicit no-data marker."""
    if data is None:
        return {"data": None, "note": f"no data returned for {label}"}
    if isinstance(data, (list, dict)) and len(data) == 0:
        return {"data": None, "note": f"no data returned for {label}"}
    return data


def merge_weight_ranges(chunks: list[Any]) -> dict[str, Any]:
    """Merge WeightRangeDTO chunks across a date range.

    Each chunk carries ``dailyWeightSummaries`` (one DailyWeightSummary per
    day with summaryDate, min/max/latestWeight and allWeightMetrics) plus
    optional ``totalAverage``/``previousDateWeight``/``nextDateWeight``.
    Later chunks win for the same summaryDate.
    """
    by_date: dict[str, dict[str, Any]] = {}
    total_average: Any = None
    previous: Any = None
    next_: Any = None
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        for entry in chunk.get("dailyWeightSummaries") or []:
            if not isinstance(entry, dict):
                continue
            day = entry.get("summaryDate")
            if day is None:
                continue
            by_date[str(day)] = entry  # later chunks win
        if chunk.get("totalAverage") is not None:
            total_average = chunk["totalAverage"]
        if chunk.get("previousDateWeight") is not None:
            previous = chunk["previousDateWeight"]
        if chunk.get("nextDateWeight") is not None:
            next_ = chunk["nextDateWeight"]
    dates = sorted(by_date)
    latest = by_date[dates[-1]] if dates else None
    result: dict[str, Any] = {
        "dailyWeightSummaries": [by_date[d] for d in dates],
        "measurements": sum(
            int(e.get("numOfWeightEntries") or 0) for e in by_date.values()
        ),
    }
    if latest is not None:
        result["latestSummaryDate"] = latest.get("summaryDate")
        result["latestWeight"] = latest.get("latestWeight")
    if total_average is not None:
        result["totalAverage"] = total_average
    if previous is not None:
        result["previousDateWeight"] = previous
    if next_ is not None:
        result["nextDateWeight"] = next_
    return result


def merge_daily_summaries(chunks: list[Any], start, end) -> dict[str, Any]:
    """Merge ApiDocumentListUserDailySummaryV2DTO chunks (``data`` lists)."""
    items: list[Any] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        items.extend(chunk.get("data") or [])
    return {
        "data": items,
        "range": {"startDate": start.isoformat(), "endDate": end.isoformat()},
        "items": len(items),
    }


def trim_activity_detail(
    detail: dict[str, Any],
    sections: list[str],
) -> dict[str, Any]:
    """Return only the requested top-level sections of an activity detail payload."""
    if not isinstance(detail, dict):
        return detail
    allowed: set[str] = set()
    for section in sections:
        allowed.update(_ACTIVITY_DETAIL_SECTIONS.get(section, [section]))
    allowed.add("activityId")
    trimmed = {k: v for k, v in detail.items() if k in allowed}
    trimmed["_sections"] = sections
    return trimmed


def to_tool_error(exc: BaseException) -> dict[str, Any]:
    """Map an exception to a model-facing error dict (never raises)."""
    from garmin_personal_api import GarminPersonalApiError, HttpError

    if isinstance(exc, HttpError):
        status = exc.status_code
        path = getattr(exc, "url", "?")
        if status == 401:
            hint = (
                "The Personal API key was rejected (401). It may have expired or been "
                "revoked. Regenerate it at connect.garmin.com/app/settings/personalApiToken, "
                "update GARMIN_PERSONAL_API_KEY (or the key file), then restart this server."
            )
        elif status == 403:
            hint = f"Forbidden (403) for {path}: the key may lack access to this endpoint."
        elif status == 404:
            hint = f"Not found (404) for {path}: check the id/date/range arguments."
        elif status == 429:
            hint = "Rate limited (429). Wait a moment and retry."
        else:
            hint = f"HTTP {status} from Garmin for {path}."
        return {"error": hint, "status": status, "path": path}
    if isinstance(exc, GarminPersonalApiError):
        message = str(exc)
        if "No personal API key" in message:
            return {
                "error": (
                    "No Garmin Personal API key configured. Set GARMIN_PERSONAL_API_KEY "
                    "to the key from connect.garmin.com/app/settings/personalApiToken, or "
                    "create the key file ~/.config/garmin/connect-personal-api-key, then "
                    "restart this server."
                )
            }
        return {"error": message}
    if isinstance(exc, ValueError):
        return {"error": str(exc)}
    return {"error": f"Unexpected error: {type(exc).__name__}: {exc}"}
