"""Response normalization: empty results, chunk merging, activity trimming, errors."""

from __future__ import annotations

from typing import Any

# Top-level keys of a single-day daily-summary payload that describe the day
# as a whole rather than per-day series (kept when merging ranges).
_SUMMARY_SCALARS = {
    "calorieInput",
    "activeTimeInSeconds",
    "averageBmrRespirationValue",
    "averageRespirationValue",
    "averageStressLevel",
    "bodyBatteryChange",
    "bodyBatteryMostRecentValue",
    "calendarDate",
    "creatorProfileId",
    "highlyActiveTimeInSeconds",
    "lowestMetabolicRateForDay",
    "moderateActivityMinutes",
    "padding",
    "restlessTimeInSeconds",
    "sleepAfternoon",
    "sleepBeforeBedTime",
    "sleepEarlyRise",
    "sleepLateSleep",
    "sleepNeed",
    "sleepRestless",
    "sleepTimeInBed",
    "sleepUnrested",
    "stepsGoal",
    "subjectiveFeelingIntValue",
    "subjectiveIntensityIntValue",
    "totalActivities",
    "totalAverageStressLevel",
    "totalBmrBurn",
    "totalBodyBatteryChargeFrom",
    "totalBodyBatteryDrain",
    "totalCalorieBurn",
    "totalHighlyActiveSeconds",
    "totalIntensityMinutes",
    "totalLowActiveSeconds",
    "totalModerateSeconds",
    "totalMovingTimeInSeconds",
    "totalRestlessHours",
    "totalSleep",
    "totalStepsGoalAboveZero",
    "totalStepDuration",
    "totalVeryActiveSeconds",
    "userStepGoalLengthInKm",
}

_ACTIVITY_DETAIL_SECTIONS: dict[str, list[str]] = {
    "summary": [
        "activityId",
        "activityUUID",
        "activityName",
        "description",
        "startTimeLocal",
        "startTimeGmt",
        "startTimeOffsetIso",
        "type",
        "eventType",
        "parentActivityId",
        "parentId",
        "duration",
        "elapsedDuration",
        "movingDuration",
        "distance",
        "elevationGain",
        "elevationLoss",
        "minElevation",
        "maxElevation",
        "calories",
        "bmrCalories",
        "averageHR",
        "maxHR",
        "averageRunningLactateThreshold",
        "averageBikingLactateThreshold",
        "averageBikingCadenceInRpm",
        "averageRunCadence",
        "maxRunCadence",
        "averageSwimSpeed",
        "averageSwolf",
        "lengths",
        "laps",
        "weatherConditionKey",
        "weatherTemperature",
        "minTemperature",
        "maxTemperature",
        "originalTimestampGMT",
        "owner",
        "ownerDisplayName",
        "activityLikeCount",
        "activityCommentCount",
        "activityPhotoCount",
        "userRoleInActivity",
        "privacy",
        "favorite",
        "calendarDate",
        "beginTimestamp",
        "endTimestamp",
        "hasPolyline",
        "hasMaps",
        "metadataAvailable",
        "totalCalcium",
        "totalCarbohydrate",
        "totalFat",
        "totalProtein",
        "averageBikingSpeed",
        "averageSwimCadence",
        "averageSwimmingSpeed",
        "maxSwimSpeed",
        "normalizingExerciseEquipment",
        "equipmentType",
        "product",
        "sportType",
        "activityTypeDTO",
        "sourceType",
        "timeZoneUnit",
        "locale",
        "logDateTime",
        "aerobicTrainingEffectMessage",
        "anaerobicTrainingEffectMessage",
        "anaerobicTrainingEffectFeedback",
        "endLapIndex",
        "hasDiveGas",
        "manualActivity",
        "requestedMap",
        "waterSurface",
    ],
    "splits": ["splits", "lapDTOs"],
    "metadata": ["metadataDTO", "activityImageDTOs", "runtimeActivityImageDTOs"],
}


class ApiError(Exception):
    """A readable, model-facing API/tool error."""


def normalize_response(data: Any, *, label: str = "response") -> Any:
    """Turn Garmin's empty (204) responses into an explicit no-data marker."""
    if data is None:
        return {"data": None, "note": f"no data returned for {label}"}
    if isinstance(data, (list, dict)) and len(data) == 0:
        return {"data": None, "note": f"no data returned for {label}"}
    return data


def merge_dto_lists(chunks: list[Any], date_key: str = "calendarDate") -> dict[str, Any]:
    """Merge a list of daily-DTO chunk responses into one combined payload.

    Returns ``{"dataItems": [...], "range": {"startDate": ..., "endDate": ...}, "chunks": n}``
    with date-keyed list entries merged across chunks by ``date_key``.
    """
    merged: dict[str, Any] = {}
    ordered_dates: list[Any] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        for item in chunk.get("dtoList") or []:
            key = item.get(date_key)
            if key is None:
                key = f"__no_date_{len(ordered_dates)}"
            if key not in merged:
                merged[key] = dict(item)
                ordered_dates.append(key)
            else:
                merged[key].update(item)
    items = [merged[k] for k in ordered_dates]
    return {"dataItems": items, "items": len(items)}


def merge_weight_ranges(chunks: list[Any]) -> dict[str, Any]:
    """Merge WeightRangeDTO chunks: union of dateWeightMap plus latest weight/date."""
    weight_map: dict[str, dict[str, Any]] = {}
    latest: dict[str, Any] = {}
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        dvm = chunk.get("dateWeightMap") or {}
        for day, entry in dvm.items():
            weight_map[day] = entry  # later chunks win
        if chunk.get("latestWeight") is not None:
            if not latest or str(chunk.get("latestDate", "")) >= str(latest.get("latestDate", "")):
                latest = {
                    "latestWeight": chunk.get("latestWeight"),
                    "latestWeightDateTime": chunk.get("latestWeightDateTime"),
                    "latestDate": chunk.get("latestDate"),
                    "unit": chunk.get("unit"),
                    "bmr": chunk.get("bmr"),
                    "hydration": chunk.get("hydration"),
                    "muscleMass": chunk.get("muscleMass"),
                    "bodyFat": chunk.get("bodyFat"),
                    "bodyWater": chunk.get("bodyWater"),
                    "boneMass": chunk.get("boneMass"),
                    "visceralFat": chunk.get("visceralFat"),
                    "metabolicAge": chunk.get("metabolicAge"),
                    "physicalAge": chunk.get("physicalAge"),
                    "profileId": chunk.get("profileId"),
                    "profilePartialUpdate": chunk.get("profilePartialUpdate"),
                }
    dates = sorted(weight_map)
    return {
        "dateWeightMap": {d: weight_map[d] for d in dates},
        "measurements": len(dates),
        **({k: v for k, v in latest.items() if v is not None} if latest else {}),
    }


def merge_daily_summaries(chunks: list[Any], start, end) -> dict[str, Any]:
    """Merge ApiDocumentListUserDailySummaryV2DTO chunks (dtoList + scalars)."""
    base: dict[str, Any] = {}
    items: list[Any] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        if not base:
            base = {k: v for k, v in chunk.items() if k != "dtoList"}
        items.extend(chunk.get("dtoList") or [])
    result = dict(base)
    result["dtoList"] = items
    result["range"] = {"startDate": start.isoformat(), "endDate": end.isoformat()}
    result["items"] = len(items)
    return result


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
