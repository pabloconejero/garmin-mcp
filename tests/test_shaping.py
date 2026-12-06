"""Tests for response shaping: empty normalization, merging, trimming, errors."""

from datetime import date

import pytest
from garmin_personal_api import HttpError

from garmin_mcp.shaping import (
    merge_daily_summaries,
    merge_dto_lists,
    merge_weight_ranges,
    normalize_response,
    to_tool_error,
    trim_activity_detail,
)


class TestNormalizeResponse:
    def test_none_becomes_note(self):
        assert normalize_response(None, label="sleep") == {
            "data": None,
            "note": "no data returned for sleep",
        }

    def test_empty_list_becomes_note(self):
        assert normalize_response([], label="steps")["data"] is None

    def test_empty_dict_becomes_note(self):
        assert normalize_response({}, label="hrv")["data"] is None

    def test_data_passes_through(self):
        payload = {"a": 1}
        assert normalize_response(payload) is payload


class TestMergeDtoLists:
    def test_merges_by_date_key(self):
        chunks = [
            {"dtoList": [{"calendarDate": "2026-01-01", "v": 1}, {"calendarDate": "2026-01-02", "v": 2}]},
            {"dtoList": [{"calendarDate": "2026-01-02", "v": 3, "extra": True}]},
        ]
        merged = merge_dto_lists(chunks)
        assert merged["items"] == 2
        assert merged["dataItems"][0] == {"calendarDate": "2026-01-01", "v": 1}
        assert merged["dataItems"][1] == {"calendarDate": "2026-01-02", "v": 3, "extra": True}

    def test_skips_non_dict_chunks(self):
        assert merge_dto_lists([None, {"dtoList": []}])["items"] == 0


class TestMergeWeightRanges:
    def test_unions_date_weight_map(self):
        chunks = [
            {
                "dateWeightMap": {"2026-01-01": {"weight": 80.0}, "2026-01-02": {"weight": 79.5}},
                "latestWeight": 79.5,
                "latestDate": "2026-01-02",
                "unit": {"format": "METRIC"},
            },
            {
                "dateWeightMap": {"2026-01-02": {"weight": 79.4}, "2026-01-03": {"weight": 79.0}},
                "latestWeight": 79.0,
                "latestDate": "2026-01-03",
            },
        ]
        merged = merge_weight_ranges(chunks)
        assert sorted(merged["dateWeightMap"]) == ["2026-01-01", "2026-01-02", "2026-01-03"]
        assert merged["dateWeightMap"]["2026-01-02"]["weight"] == 79.4  # later chunk wins
        assert merged["measurements"] == 3
        assert merged["latestWeight"] == 79.0


class TestMergeDailySummaries:
    def test_keeps_scalars_and_concatenates_list(self):
        chunks = [
            {"totalSteps": 10000, "dtoList": [{"calendarDate": "2026-01-01"}]},
            {"totalSteps": 999, "dtoList": [{"calendarDate": "2026-01-02"}]},
        ]
        merged = merge_daily_summaries(chunks, date(2026, 1, 1), date(2026, 1, 2))
        assert merged["totalSteps"] == 10000  # first chunk's scalars kept
        assert [d["calendarDate"] for d in merged["dtoList"]] == ["2026-01-01", "2026-01-02"]
        assert merged["range"] == {"startDate": "2026-01-01", "endDate": "2026-01-02"}
        assert merged["items"] == 2


class TestTrimActivityDetail:
    def test_summary_only(self):
        detail = {
            "activityId": 1,
            "activityName": "Run",
            "distance": 5000,
            "splits": [{"big": True}],
            "metadataDTO": {"x": 1},
        }
        trimmed = trim_activity_detail(detail, ["summary"])
        assert trimmed["activityName"] == "Run"
        assert "splits" not in trimmed
        assert "metadataDTO" not in trimmed
        assert trimmed["_sections"] == ["summary"]

    def test_with_splits(self):
        detail = {"activityId": 2, "splits": [1, 2], "metadataDTO": {"x": 1}}
        trimmed = trim_activity_detail(detail, ["summary", "splits"])
        assert trimmed["splits"] == [1, 2]
        assert "metadataDTO" not in trimmed

    def test_full_keeps_everything_listed(self):
        detail = {"activityId": 3, "splits": [], "metadataDTO": {}, "activityName": "x"}
        trimmed = trim_activity_detail(detail, ["summary", "splits", "metadata"])
        assert "splits" in trimmed and "metadataDTO" in trimmed and "activityName" in trimmed


class TestToToolError:
    def test_http_401_hint(self):
        exc = HttpError(status_code=401, method="GET", url="/x", response_text="")
        result = to_tool_error(exc)
        assert "401" in result["error"]
        assert "personalApiToken" in result["error"]

    def test_http_404(self):
        exc = HttpError(status_code=404, method="GET", url="/activity-service/activity/9", response_text="")
        result = to_tool_error(exc)
        assert result["status"] == 404
        assert "404" in result["error"]

    def test_value_error(self):
        result = to_tool_error(ValueError("bad date"))
        assert result == {"error": "bad date"}

    def test_missing_api_key_gets_setup_hint(self):
        from garmin_personal_api import GarminPersonalApiError

        exc = GarminPersonalApiError(
            "No personal API key was provided. Pass --api-key/api_key, set "
            "GARMIN_PERSONAL_API_KEY, or create /home/x/.config/garmin/connect-personal-api-key."
        )
        result = to_tool_error(exc)
        assert "GARMIN_PERSONAL_API_KEY" in result["error"]
        assert "personalApiToken" in result["error"]

    def test_other_api_error_passes_message(self):
        from garmin_personal_api import GarminPersonalApiError

        result = to_tool_error(GarminPersonalApiError("Token exchange failed"))
        assert result == {"error": "Token exchange failed"}

    def test_unknown_exception(self):
        result = to_tool_error(RuntimeError("boom"))
        assert "Unexpected error" in result["error"]
        assert "boom" in result["error"]
