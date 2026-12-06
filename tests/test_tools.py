"""Behavioral tests for tools using the FakeClient (no credentials, no network)."""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from datetime import date, timedelta

import pytest
from garmin_personal_api import HttpError

from conftest import Queue

from garmin_mcp import deps
from garmin_mcp.tools import activities, body, nutrition, profile, sleep, wellness

TODAY = date.today()


def _iso_days_ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


# ---------------------------------------------------------------- activities


def test_search_single_page(fake_client):
    client = fake_client({"search_activities": [{"activityId": 1}, {"activityId": 2}]})
    result = activities.search_activities(start_date=_iso_days_ago(10), end_date=_iso_days_ago(1))
    assert result["count"] == 2
    assert len(client.calls) == 1


def test_search_auto_paginates_until_short_page(fake_client):
    page1 = [{"activityId": i} for i in range(3)]
    page2 = [{"activityId": 99}]
    client = fake_client({"search_activities": Queue([page1, page2])})
    result = activities.search_activities(limit=3, auto_paginate=True)
    assert result["count"] == 4
    starts = [kwargs["start"] for _, _, kwargs in client.calls]
    assert starts == [0, 3]


def test_search_respects_max_activities(fake_client):
    big_page = [{"activityId": i} for i in range(100)]
    fake_client({"search_activities": Queue([big_page, big_page, big_page])})
    result = activities.search_activities(limit=100, auto_paginate=True, max_activities=150)
    assert result["count"] == 150
    assert result["truncated"] is True


def test_search_invalid_date_returns_error(fake_client):
    fake_client()
    result = activities.search_activities(start_date="not-a-date")
    assert "error" in result


def test_get_activity_trims_by_default(fake_client):
    fake_client(
        {
            "get_activity": {
                "activityId": 42,
                "activityName": "Morning Run",
                "summaryDTO": {"distance": 5000, "duration": 1800.0},
                "splitSummaries": [{"lap": 1}],
                "metadataDTO": {"foo": "bar"},
            }
        }
    )
    result = activities.get_activity(42)
    assert result["activityName"] == "Morning Run"
    assert result["summaryDTO"]["distance"] == 5000
    assert "splitSummaries" not in result
    assert "metadataDTO" not in result


def test_get_activity_full_sections(fake_client):
    fake_client(
        {
            "get_activity": {
                "activityId": 7,
                "splitSummaries": [1],
                "metadataDTO": {"m": 1},
                "diveInfo": {},
            }
        }
    )
    result = activities.get_activity(7, sections="full")
    assert result["splitSummaries"] == [1]
    assert result["metadataDTO"] == {"m": 1}
    assert "diveInfo" in result


def test_download_activity_file_writes_zip(fake_client, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ACTIVITY.fit", b"fitdata")
        zf.writestr("activity.json", b"{}")
    payload = buf.getvalue()

    client = fake_client({"download_activity": payload})
    result = activities.download_activity_file(123, dest_dir=str(tmp_path))

    assert "error" not in result
    saved = tmp_path / "activity_123.zip"
    assert saved.exists()
    assert saved.read_bytes() == payload
    assert result["saved_to"] == str(saved)
    assert result["size_bytes"] == len(payload)
    assert sorted(result["contents"]) == ["ACTIVITY.fit", "activity.json"]


# --------------------------------------------------------------------- sleep


def test_sleep_single_day(fake_client):
    fake_client({"get_daily_sleep": {"calendarDate": _iso_days_ago(1), "sleepTimeSeconds": 27000}})
    result = sleep.get_sleep(date=_iso_days_ago(1))
    assert result["sleepTimeSeconds"] == 27000


def test_sleep_single_day_no_data(fake_client):
    fake_client({"get_daily_sleep": None})
    result = sleep.get_sleep(date=_iso_days_ago(1))
    assert result["data"] is None
    assert "note" in result


def test_sleep_range_chunks_at_31_days(fake_client):
    client = fake_client(
        {
            "get_daily_sleep_summaries": Queue(
                [
                    [{"calendarDate": _iso_days_ago(40)}],
                    [{"calendarDate": _iso_days_ago(5)}, {"calendarDate": _iso_days_ago(1)}],
                ]
            )
        }
    )
    result = sleep.get_sleep(start_date=_iso_days_ago(40), end_date=_iso_days_ago(1))
    assert len(client.calls) == 2  # 40 days -> 31 + 9
    assert result["count"] == 3
    assert result["range"]["startDate"] == _iso_days_ago(40)


# ------------------------------------------------------------------ wellness


def test_daily_snapshot_merges_metrics_and_isolates_errors(fake_client):
    def boom(*args, **kwargs):
        raise RuntimeError("hrv exploded")

    fake_client(
        {
            "get_daily_sleep": {"sleepTimeSeconds": 25200},
            "get_daily_steps": [{"totalSteps": 8000}],
            "get_daily_summaries": {
                "data": [{"calendarDate": _iso_days_ago(2), "movement": {"steps": 8123}}]
            },
            "get_daily_hrv": boom,
        }
    )
    result = wellness.get_daily_snapshot(date=_iso_days_ago(2))
    assert result["date"] == _iso_days_ago(2)
    assert result["metrics"]["sleep"]["sleepTimeSeconds"] == 25200
    assert result["metrics"]["steps"]["totalSteps"] == 8000
    assert result["metrics"]["dailySummary"]["movement"]["steps"] == 8123
    assert result["metrics"]["heartRate"] is None
    assert "hrv" in result["errors"]


def test_daily_snapshot_excludes_intraday_series_by_default(fake_client):
    day = _iso_days_ago(2)
    fake_client(
        {
            "get_daily_heart_rate": {
                "calendarDate": day,
                "maxHeartRate": 180,
                "minHeartRate": 42,
                "restingHeartRate": 55,
                "heartRateValues": [[1, 60]] * 400,
                "heartRateValueDescriptors": [{"key": "hr"}],
            },
            "get_daily_spo2": {
                "calendarDate": day,
                "averageSpO2": 96,
                "latestSpO2": 97,
                "monitoringEnvironmentValues": [[1, 1]] * 240,
                "monitoringEnvironmentValuesDescriptorList": [{"key": "env"}],
                "spO2HourlyAverages": [[2, 96]] * 24,
                "spO2HourlyAveragesDescriptorList": [{"key": "avg"}],
            },
            "get_daily_body_battery": {
                "date": day,
                "bodyBatteryValuesArray": [[3, 50]] * 100,
                "bodyBatteryValueDescriptorDTOList": [{"key": "bb"}],
                "endOfDayValue": 70,
                "charged": 20,
                "drained": 30,
            },
        }
    )
    result = wellness.get_daily_snapshot(date=day)
    metrics = result["metrics"]
    # Series dropped...
    assert "heartRateValues" not in metrics["heartRate"]
    assert "heartRateValueDescriptors" not in metrics["heartRate"]
    assert "monitoringEnvironmentValues" not in metrics["spo2"]
    assert "spO2HourlyAverages" not in metrics["spo2"]
    assert "bodyBatteryValuesArray" not in metrics["bodyBattery"]
    assert "bodyBatteryValueDescriptorDTOList" not in metrics["bodyBattery"]
    # ...but summary values kept.
    assert metrics["heartRate"]["maxHeartRate"] == 180
    assert metrics["heartRate"]["restingHeartRate"] == 55
    assert metrics["spo2"]["averageSpO2"] == 96
    assert metrics["bodyBattery"]["endOfDayValue"] == 70


def test_daily_snapshot_include_series_keeps_intraday_data(fake_client):
    day = _iso_days_ago(2)
    fake_client(
        {
            "get_daily_heart_rate": {"calendarDate": day, "heartRateValues": [[1, 60]]},
            "get_daily_spo2": {
                "calendarDate": day,
                "spO2HourlyAverages": [[2, 96]],
                "monitoringEnvironmentValues": [[1, 1]],
            },
            "get_daily_body_battery": {"date": day, "bodyBatteryValuesArray": [[3, 50]]},
        }
    )
    result = wellness.get_daily_snapshot(date=day, include_series=True)
    metrics = result["metrics"]
    assert metrics["heartRate"]["heartRateValues"] == [[1, 60]]
    assert metrics["spo2"]["spO2HourlyAverages"] == [[2, 96]]
    assert metrics["spo2"]["monitoringEnvironmentValues"] == [[1, 1]]
    assert metrics["bodyBattery"]["bodyBatteryValuesArray"] == [[3, 50]]


def test_wellness_range_chunks_steps(fake_client):
    client = fake_client(
        {
            "get_daily_steps": Queue(
                [
                    [{"calendarDate": _iso_days_ago(60), "totalSteps": 1}],
                    [{"calendarDate": _iso_days_ago(30), "totalSteps": 2}],
                    [{"calendarDate": _iso_days_ago(1), "totalSteps": 3}],
                ]
            )
        }
    )
    result = wellness.get_wellness_range(start_date=_iso_days_ago(60), end_date=_iso_days_ago(1), metrics=["steps"])
    assert len(client.calls) == 3  # 60 days -> 28 + 28 + 4
    assert result["metrics"]["steps"] == [
        {"calendarDate": _iso_days_ago(60), "totalSteps": 1},
        {"calendarDate": _iso_days_ago(30), "totalSteps": 2},
        {"calendarDate": _iso_days_ago(1), "totalSteps": 3},
    ]
    assert result["range"]["days"] == 60


def test_wellness_range_unknown_metric(fake_client):
    fake_client()
    result = wellness.get_wellness_range(metrics=["steps", "moonPhase"])
    assert "error" in result
    assert "moonPhase" in result["error"]


def _always_http_error(status: int):
    def raise_http(*args, **kwargs):
        raise HttpError(status_code=status, method="GET", url="/x", response_text="")

    return raise_http


def test_wellness_range_503_retries_exactly_three_times(fake_client, monkeypatch):
    """With MAX_RETRIES=2 a permanently failing endpoint receives exactly 3
    requests (1 attempt + 2 retries): deps.call must not nest."""
    client = fake_client({"get_daily_steps": _always_http_error(503)})
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    monkeypatch.setattr(deps, "RETRY_BACKOFF_SECONDS", 0.0)
    result = wellness.get_wellness_range(
        start_date=_iso_days_ago(3), end_date=_iso_days_ago(1), metrics=["steps"]
    )
    assert len(client.calls) == 3
    assert "steps" in result["errors"]


def test_daily_snapshot_503_retries_exactly_three_times(fake_client, monkeypatch):
    """Same as above through get_daily_snapshot: no nested deps.call."""
    client = fake_client({"get_daily_steps": _always_http_error(503)})
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    monkeypatch.setattr(deps, "RETRY_BACKOFF_SECONDS", 0.0)
    result = wellness.get_daily_snapshot(date=_iso_days_ago(2))
    steps_calls = [c for c in client.calls if c[0] == "get_daily_steps"]
    assert len(steps_calls) == 3
    assert "steps" in result["errors"]


def test_daily_snapshot_value_error_not_retried(fake_client, monkeypatch):
    """Non-transient errors are not retried, even with retry budget left."""

    def bad_value(*args, **kwargs):
        raise ValueError("bad value")

    client = fake_client({"get_daily_steps": bad_value})
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    monkeypatch.setattr(deps, "RETRY_BACKOFF_SECONDS", 0.0)
    result = wellness.get_daily_snapshot(date=_iso_days_ago(2))
    steps_calls = [c for c in client.calls if c[0] == "get_daily_steps"]
    assert len(steps_calls) == 1
    assert "steps" in result["errors"]


def test_hrv_single_day_no_data(fake_client):
    fake_client({"get_daily_hrv": None})
    result = wellness.get_hrv(date=_iso_days_ago(3))
    assert result["data"] is None
    assert "note" in result


def test_hrv_range_merges_summaries(fake_client):
    # 100-day range exceeds the 90-day HRV chunk cap -> two calls, merged.
    client = fake_client(
        {
            "get_daily_hrv_summaries": Queue(
                [
                    {"hrvSummaries": [{"calendarDate": _iso_days_ago(11), "lastNight": 5}]},
                    {"hrvSummaries": [{"calendarDate": _iso_days_ago(1), "lastNight": 6}]},
                ]
            )
        }
    )
    result = wellness.get_hrv(start_date=_iso_days_ago(100), end_date=_iso_days_ago(1))
    assert len(client.calls) == 2
    assert result["count"] == 2
    assert result["hrvSummaries"][1]["lastNight"] == 6


# ---------------------------------------------------------------------- body


def test_weight_range_merges_daily_summaries(fake_client):
    # 400-day range exceeds the 364-day weight cap -> two calls, merged.
    client = fake_client(
        {
            "get_weight_measurements": Queue(
                [
                    {
                        "dailyWeightSummaries": [
                            {"summaryDate": _iso_days_ago(400), "numOfWeightEntries": 1, "latestWeight": 80.0},
                        ],
                    },
                    {
                        "dailyWeightSummaries": [
                            {"summaryDate": _iso_days_ago(1), "numOfWeightEntries": 2, "latestWeight": 78.5},
                        ],
                        "totalAverage": {"weight": 79.2},
                    },
                ]
            )
        }
    )
    result = body.get_weight(start_date=_iso_days_ago(400), end_date=_iso_days_ago(1))
    assert len(client.calls) == 2
    assert result["measurements"] == 3
    assert result["latestWeight"] == 78.5
    assert result["latestSummaryDate"] == _iso_days_ago(1)
    assert result["totalAverage"] == {"weight": 79.2}


def test_weight_trims_daily_summaries_by_default(fake_client):
    day = _iso_days_ago(1)
    fake_client(
        {
            "get_weight_measurements": {
                "dailyWeightSummaries": [
                    {
                        "summaryDate": day,
                        "numOfWeightEntries": 2,
                        "minWeight": 78000,
                        "maxWeight": 79000,
                        "latestWeight": 78500,
                        "allWeightMetrics": [
                            {"dateWeightDTO": {"weight": 78500, "bmi": None}, "muscleMass": None}
                        ],
                    }
                ]
            }
        }
    )
    result = body.get_weight(start_date=day, end_date=day)
    entry = result["dailyWeightSummaries"][0]
    assert set(entry) == {
        "summaryDate",
        "numOfWeightEntries",
        "minWeight",
        "maxWeight",
        "latestWeight",
    }
    # The overall latest measurement is still exposed.
    assert result["latestWeight"] == 78500
    assert result["latestSummaryDate"] == day


def test_weight_include_all_keeps_all_weight_metrics(fake_client):
    day = _iso_days_ago(1)
    client = fake_client(
        {
            "get_weight_measurements": {
                "dailyWeightSummaries": [
                    {
                        "summaryDate": day,
                        "numOfWeightEntries": 1,
                        "minWeight": 78000,
                        "maxWeight": 79000,
                        "latestWeight": 78500,
                        "allWeightMetrics": [{"dateWeightDTO": {"weight": 78500}}],
                    }
                ]
            }
        }
    )
    result = body.get_weight(start_date=day, end_date=day, include_all=True)
    entry = result["dailyWeightSummaries"][0]
    assert entry["allWeightMetrics"] == [{"dateWeightDTO": {"weight": 78500}}]
    # The flat /weight-service/weight/all endpoint is no longer used.
    assert [name for name, _, _ in client.calls] == ["get_weight_measurements"]


def test_fitness_metrics_combines_vo2max_and_age(fake_client):
    client = fake_client(
        {
            "get_daily_vo2_max": [{"vo2Max": 52.1}],
            "get_fitness_age": {"fitnessAge": 31},
        }
    )
    result = body.get_fitness_metrics(start_date=_iso_days_ago(30), end_date=_iso_days_ago(1), sport="running,cycling")
    assert result["vo2max"] == [{"vo2Max": 52.1}]
    assert result["fitnessAge"] == {"fitnessAge": 31}
    _, _, kwargs = client.calls[0]
    assert kwargs["sport"] == ["running", "cycling"]


# ----------------------------------------------------------------- nutrition


def test_nutrition_sends_explicit_flags_by_default(fake_client):
    client = fake_client({"get": {"totalConsumption": [1]}})
    result = nutrition.get_nutrition(date=_iso_days_ago(1))
    assert result["totalConsumption"] == [1]
    method_name, args, kwargs = client.calls[0]
    assert method_name == "get"
    assert args[0] == f"/nutrition-service/food/logs/{_iso_days_ago(1)}"
    # API defaults are true; the tool must send false explicitly to opt out.
    assert kwargs["params"] == {"includeGoals": "false", "includeMedia": "false"}


def test_nutrition_with_flags_uses_query_params(fake_client):
    client = fake_client({"get": {"foodLogs": [], "goals": {}}})
    result = nutrition.get_nutrition(date=_iso_days_ago(1), include_goals=True, include_media=True)
    assert result["foodLogs"] == []
    method_name, args, kwargs = client.calls[0]
    assert method_name == "get"
    assert kwargs["params"] == {"includeGoals": "true", "includeMedia": "true"}


# ------------------------------------------------------------------- profile


def test_profile_merges_settings_and_zones(fake_client):
    fake_client(
        {
            "get_user_profile_settings": {"gender": "M"},
            "get_heart_rate_zones": {"zones": [1, 2, 3]},
        }
    )
    result = profile.get_profile()
    assert result["settings"] == {"gender": "M"}
    assert result["heartRateZones"] == {"zones": [1, 2, 3]}
    assert "errors" not in result


# -------------------------------------------------------------------- server


def test_server_strips_nulls_from_tool_responses(fake_client):
    import garmin_mcp.server as server_mod

    fake_client(
        {
            "get_daily_sleep": {
                "calendarDate": _iso_days_ago(1),
                "sleepTimeSeconds": 27000,
                "notes": None,
                "nested": {"value": 1, "unused": None},
            }
        }
    )
    srv = server_mod.create_server()
    result = asyncio.run(srv.call_tool("get_sleep", {"date": _iso_days_ago(1)}))
    payload = json.loads(result.content[0].text)
    assert payload["sleepTimeSeconds"] == 27000
    assert "notes" not in payload
    assert "unused" not in payload["nested"]


def test_server_no_data_marker_drops_null_key(fake_client):
    """The {"data": null, "note": ...} marker is compacted to {"note": ...}."""
    import garmin_mcp.server as server_mod

    fake_client({"get_daily_sleep": None})
    srv = server_mod.create_server()
    result = asyncio.run(srv.call_tool("get_sleep", {"date": _iso_days_ago(1)}))
    payload = json.loads(result.content[0].text)
    assert "data" not in payload
    assert "note" in payload


def test_server_registers_expected_tools(monkeypatch):
    import importlib

    import garmin_mcp.server as server_mod

    monkeypatch.delenv("GARMIN_MCP_ENABLE_WOMENS_HEALTH", raising=False)
    importlib.reload(server_mod)
    srv = server_mod.create_server()
    names = {t.name for t in asyncio.run(srv.list_tools())}
    assert names == {
        "search_activities",
        "get_activity",
        "get_activity_workouts",
        "list_activity_types",
        "download_activity_file",
        "get_sleep",
        "get_daily_snapshot",
        "get_wellness_range",
        "get_heart_rate",
        "get_hrv",
        "get_weight",
        "get_weight_goals",
        "get_fitness_metrics",
        "get_nutrition",
        "get_profile",
    }


def test_server_womens_health_opt_in(monkeypatch):
    import importlib

    import garmin_mcp.server as server_mod

    monkeypatch.setenv("GARMIN_MCP_ENABLE_WOMENS_HEALTH", "true")
    importlib.reload(server_mod)
    srv = server_mod.create_server()
    names = {t.name for t in asyncio.run(srv.list_tools())}
    assert "get_menstrual_cycle" in names

    monkeypatch.delenv("GARMIN_MCP_ENABLE_WOMENS_HEALTH")
    importlib.reload(server_mod)
    srv = server_mod.create_server()
    names = {t.name for t in asyncio.run(srv.list_tools())}
    assert "get_menstrual_cycle" not in names
