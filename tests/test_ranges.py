"""Tests for date parsing, range normalization and chunking."""

from datetime import date, timedelta

import pytest

from garmin_mcp.ranges import (
    chunk_ranges,
    days_between,
    normalize_range,
    parse_date,
    resolve_auto_window,
)

TODAY = date(2026, 12, 6)  # a Sunday


class TestParseDate:
    def test_iso(self):
        assert parse_date("2026-01-15", today=TODAY) == date(2026, 1, 15)

    def test_today(self):
        assert parse_date("today", today=TODAY) == TODAY

    def test_yesterday(self):
        assert parse_date("yesterday", today=TODAY) == TODAY - timedelta(days=1)

    def test_case_insensitive(self):
        assert parse_date("TODAY", today=TODAY) == TODAY

    def test_last_7d(self):
        assert parse_date("last_7d", today=TODAY) == TODAY - timedelta(days=7)

    def test_last_nd(self):
        assert parse_date("last_90d", today=TODAY) == TODAY - timedelta(days=90)

    def test_last_nw(self):
        assert parse_date("last_2w", today=TODAY) == TODAY - timedelta(weeks=2)

    def test_last_weekday_most_recent(self):
        # TODAY is Sunday (weekday 6); last monday = 6 days ago.
        assert parse_date("last_monday", today=TODAY) == TODAY - timedelta(days=6)

    def test_last_weekday_today_is_that_day(self):
        # last_sunday on a Sunday -> previous week's Sunday.
        assert parse_date("last_sunday", today=TODAY) == TODAY - timedelta(days=7)

    def test_future_clamped(self):
        assert parse_date("2030-01-01", today=TODAY) == TODAY

    def test_invalid_raises(self):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            parse_date("not-a-date", today=TODAY)

    def test_none_raises(self):
        with pytest.raises(ValueError, match="required"):
            parse_date(None, field="date", today=TODAY)

    def test_date_object_passes_through(self):
        assert parse_date(date(2026, 5, 1), today=TODAY) == date(2026, 5, 1)


class TestNormalizeRange:
    def test_both_given(self):
        assert normalize_range("2026-01-01", "2026-01-31", today=TODAY) == (
            date(2026, 1, 1),
            date(2026, 1, 31),
        )

    def test_end_defaults_to_today(self):
        assert normalize_range("2026-01-01", None, today=TODAY) == (date(2026, 1, 1), TODAY)

    def test_start_defaults_to_end(self):
        assert normalize_range(None, "2026-01-15", today=TODAY) == (
            date(2026, 1, 15),
            date(2026, 1, 15),
        )

    def test_no_dates_is_today(self):
        assert normalize_range(None, None, today=TODAY) == (TODAY, TODAY)

    def test_start_after_end_raises(self):
        with pytest.raises(ValueError, match="start_date"):
            normalize_range("2026-02-01", "2026-01-01", today=TODAY)


class TestChunkRanges:
    def test_single_chunk(self):
        assert chunk_ranges(date(2026, 1, 1), date(2026, 1, 10), 31) == [
            (date(2026, 1, 1), date(2026, 1, 10))
        ]

    def test_exact_cap(self):
        assert chunk_ranges(date(2026, 1, 1), date(2026, 1, 31), 31) == [
            (date(2026, 1, 1), date(2026, 1, 31))
        ]

    def test_over_cap_splits(self):
        chunks = chunk_ranges(date(2026, 1, 1), date(2026, 2, 15), 31)
        assert chunks == [
            (date(2026, 1, 1), date(2026, 1, 31)),
            (date(2026, 2, 1), date(2026, 2, 15)),
        ]

    def test_no_gaps_or_overlaps(self):
        chunks = chunk_ranges(date(2026, 1, 1), date(2026, 6, 30), 28)
        for (_, chunk_end), (next_start, _) in zip(chunks, chunks[1:]):
            assert next_start == chunk_end + timedelta(days=1)
        assert chunks[0][0] == date(2026, 1, 1)
        assert chunks[-1][1] == date(2026, 6, 30)

    def test_invalid_max_days(self):
        with pytest.raises(ValueError):
            chunk_ranges(date(2026, 1, 1), date(2026, 1, 2), 0)


class TestHelpers:
    def test_days_between_inclusive(self):
        assert days_between(date(2026, 1, 1), date(2026, 1, 1)) == 1
        assert days_between(date(2026, 1, 1), date(2026, 1, 31)) == 31

    def test_resolve_auto_window_defaults(self):
        assert resolve_auto_window(None, None, 30, today=TODAY) == (
            TODAY - timedelta(days=29),
            TODAY,
        )

    def test_resolve_auto_window_partial(self):
        assert resolve_auto_window("2026-01-01", None, 30, today=TODAY) == (
            date(2026, 1, 1),
            TODAY,
        )
