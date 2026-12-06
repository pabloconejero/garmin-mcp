"""Behavioral tests for tools using the FakeClient (no credentials, no network)."""

from __future__ import annotations

import asyncio
import io
import zipfile
from datetime import date, timedelta

import pytest

from conftest import Queue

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
                "distance": 5000,
                "splits": [{"lap": 1}],
                "metadataDTO": {"foo": "bar"},
            }
        }
    )
    result = activities.get_activity(42)
    assert result["activityName"] == "Morning Run"
    assert "splits" not in result
    assert "metadataDTO" not in result


def test_get_activity_full_sections(fake_client):
    fake_client({"get_activity": {"activityId": 7, "splits": [1], "metadataDTO": {"m": 1}}})
    result = activities.get_activity(7, sections="full")
    assert result["splits"] == [1]
    assert result["metadataDTO"] == {"m": 1}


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
            "get_daily_hrv": boom,
        }
    )
    result = wellness.get_daily_snapshot(date=_iso_days_ago(2))
    assert result["date"] == _iso_days_ago(2)
    assert result["metrics"]["sleep"]["sleepTimeSeconds"] == 25200
    assert result["metrics"]["steps"]["totalSteps"] == 8000
    assert result["metrics"]["heartRate"] is None
    assert "hrv" in result["errors"]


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


def test_weight_range_merges_map(fake_client):
    # 400-day range exceeds the 364-day weight cap -> two calls, merged.
    client = fake_client(
        {
            "get_weight_measurements": Queue(
                [
                    {"dateWeightMap": {_iso_days_ago(400): {"weight": 80.0}}, "latestWeight": 80.0, "latestDate": _iso_days_ago(400)},
                    {"dateWeightMap": {_iso_days_ago(1): {"weight": 78.5}}, "latestWeight": 78.5, "latestDate": _iso_days_ago(1)},
                ]
            )
        }
    )
    result = body.get_weight(start_date=_iso_days_ago(400), end_date=_iso_days_ago(1))
    assert len(client.calls) == 2
    assert result["measurements"] == 2
    assert result["latestWeight"] == 78.5


def test_weight_include_all_uses_flat_endpoint(fake_client):
    client = fake_client({"get": [{"calendarDate": _iso_days_ago(1), "weight": 77.0}]})
    result = body.get_weight(start_date=_iso_days_ago(1), end_date=_iso_days_ago(1), include_all=True)
    assert result["measurements"][0]["weight"] == 77.0
    method_name, args, _ = client.calls[0]
    assert method_name == "get"
    assert args[0].startswith("/weight-service/weight/all/")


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


def test_nutrition_default_uses_wrapper(fake_client):
    client = fake_client({"get_daily_food_logs": {"totalConsumption": [1]}})
    result = nutrition.get_nutrition(date=_iso_days_ago(1))
    assert result["totalConsumption"] == [1]
    assert client.calls[0][0] == "get_daily_food_logs"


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
