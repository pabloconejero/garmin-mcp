"""Tests for response shaping: empty normalization, merging, trimming, errors."""

from datetime import date

import pytest
from garmin_personal_api import HttpError

from garmin_mcp.shaping import (
    merge_daily_summaries,
    merge_weight_ranges,
    normalize_response,
    strip_none,
    to_tool_error,
    trim_activity_detail,
)


class TestStripNone:
    def test_removes_none_keys_recursively(self):
        payload = {
            "a": None,
            "b": {"c": None, "d": 1},
            "e": [{"f": None, "g": 2}, None],
        }
        assert strip_none(payload) == {"b": {"d": 1}, "e": [{"g": 2}, None]}

    def test_keeps_falsy_non_none_values(self):
        payload = {
            "zero": 0,
            "false": False,
            "empty_str": "",
            "empty_list": [],
            "empty_dict": {},
            "null": None,
        }
        assert strip_none(payload) == {
            "zero": 0,
            "false": False,
            "empty_str": "",
            "empty_list": [],
            "empty_dict": {},
        }

    def test_non_containers_pass_through(self):
        assert strip_none(42) == 42
        assert strip_none("x") == "x"
        assert strip_none(None) is None

    def test_does_not_mutate_input(self):
        payload = {"a": {"b": None}}
        strip_none(payload)
        assert payload == {"a": {"b": None}}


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


class TestMergeWeightRanges:
    def test_merges_daily_weight_summaries(self):
        chunks = [
            {
                "dailyWeightSummaries": [
                    {"summaryDate": "2026-01-01", "numOfWeightEntries": 2, "latestWeight": 80.0},
                    {"summaryDate": "2026-01-02", "numOfWeightEntries": 1, "latestWeight": 79.5},
                ],
                "totalAverage": {"weight": 79.8},
            },
            {
                "dailyWeightSummaries": [
                    {"summaryDate": "2026-01-02", "numOfWeightEntries": 1, "latestWeight": 79.4},
                    {"summaryDate": "2026-01-03", "numOfWeightEntries": 1, "latestWeight": 79.0},
                ],
            },
        ]
        merged = merge_weight_ranges(chunks)
        dates = [e["summaryDate"] for e in merged["dailyWeightSummaries"]]
        assert dates == ["2026-01-01", "2026-01-02", "2026-01-03"]
        # later chunk wins for the same summaryDate
        assert merged["dailyWeightSummaries"][1]["latestWeight"] == 79.4
        assert merged["measurements"] == 4  # sum of numOfWeightEntries
        assert merged["latestWeight"] == 79.0
        assert merged["latestSummaryDate"] == "2026-01-03"
        assert merged["totalAverage"] == {"weight": 79.8}

    def test_empty_chunks(self):
        merged = merge_weight_ranges([None, {}])
        assert merged["dailyWeightSummaries"] == []
        assert merged["measurements"] == 0
        assert "latestWeight" not in merged


class TestMergeDailySummaries:
    def test_concatenates_data_lists(self):
        chunks = [
            {"data": [{"calendarDate": "2026-01-01", "uuid": "a"}]},
            {"data": [{"calendarDate": "2026-01-02", "uuid": "b"}]},
        ]
        merged = merge_daily_summaries(chunks, date(2026, 1, 1), date(2026, 1, 2))
        assert [d["calendarDate"] for d in merged["data"]] == ["2026-01-01", "2026-01-02"]
        assert merged["range"] == {"startDate": "2026-01-01", "endDate": "2026-01-02"}
        assert merged["items"] == 2

    def test_skips_non_dict_chunks(self):
        merged = merge_daily_summaries([None, {"data": []}], date(2026, 1, 1), date(2026, 1, 1))
        assert merged["items"] == 0


class TestTrimActivityDetail:
    def test_summary_only(self):
        detail = {
            "activityId": 1,
            "activityName": "Run",
            "summaryDTO": {"distance": 5000, "duration": 1800.0},
            "splitSummaries": [{"big": True}],
            "metadataDTO": {"x": 1},
        }
        trimmed = trim_activity_detail(detail, ["summary"])
        assert trimmed["activityName"] == "Run"
        assert trimmed["summaryDTO"] == {"distance": 5000, "duration": 1800.0}
        assert "splitSummaries" not in trimmed
        assert "metadataDTO" not in trimmed
        assert trimmed["_sections"] == ["summary"]

    def test_with_splits(self):
        detail = {"activityId": 2, "splitSummaries": [1, 2], "metadataDTO": {"x": 1}}
        trimmed = trim_activity_detail(detail, ["summary", "splits"])
        assert trimmed["splitSummaries"] == [1, 2]
        assert "metadataDTO" not in trimmed

    def test_full_keeps_everything_listed(self):
        detail = {
            "activityId": 3,
            "splitSummaries": [],
            "metadataDTO": {},
            "activityName": "x",
            "diveInfo": {},
        }
        trimmed = trim_activity_detail(detail, ["summary", "splits", "metadata"])
        assert "splitSummaries" in trimmed
        assert "metadataDTO" in trimmed
        assert "diveInfo" in trimmed
        assert "activityName" in trimmed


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
