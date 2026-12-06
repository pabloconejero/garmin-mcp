"""Shared fixtures: a fake Garmin client that records calls and returns canned data."""

from __future__ import annotations

from typing import Any

import pytest
from garmin_personal_api import GarminPersonalApiClient

from garmin_mcp import deps

# Only methods that actually exist on the real client may be faked, so a
# typo'd or renamed client method fails loudly instead of silently passing.
_REAL_CLIENT_METHODS = {n for n in dir(GarminPersonalApiClient) if not n.startswith("_")}


class Queue:
    """Marks a response as a per-call queue (popped one item per call)."""

    def __init__(self, items: list[Any]):
        self.items = list(items)

    def pop(self) -> Any:
        return self.items.pop(0) if self.items else None


class FakeClient:
    """Mimics GarminPersonalApiClient for offline tool tests.

    Configure responses via ``responses`` (method name -> value or callable).
    Values may be lists to be popped one per call (for pagination/chunking).
    """

    def __init__(self, responses: dict[str, Any] | None = None):
        self.responses = responses or {}
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        # Default empty responses for everything.
        self._defaults: dict[str, Any] = {
            "search_activities": [],
            "get_activity": {},
            "get_activity_workouts": [],
            "get_activity_types": [],
            "download_activity": b"",
            "get_daily_sleep": None,
            "get_daily_sleep_summaries": [],
            "get_daily_summaries": {"data": []},
            "get_daily_steps": [],
            "get_daily_stress": [],
            "get_daily_body_battery": [],
            "get_daily_heart_rate": None,
            "get_daily_hrv": None,
            "get_daily_hrv_summaries": {"hrvSummaries": []},
            "get_daily_spo2": None,
            "get_daily_hydration": [],
            "get_weight_measurements": {},
            "get_effective_weight_goals": None,
            "get_daily_vo2_max": [],
            "get_fitness_age": None,
            "get_daily_food_logs": None,
            "get_user_profile_settings": None,
            "get_heart_rate_zones": None,
            "get_menstrual_cycle_summary": None,
            "get_menstrual_cycle_day_view": None,
        }

    def _respond(self, name: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        if name in self.responses:
            value = self.responses[name]
            if callable(value):
                return value(*args, **kwargs)
            if isinstance(value, Queue):
                return value.pop()
            return value
        return self._defaults.get(name)

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in _REAL_CLIENT_METHODS:
            raise AttributeError(
                f"FakeClient has no method {name!r} (not on GarminPersonalApiClient)"
            )

        def _method(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            return self._respond(name, args, kwargs)

        return _method


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch):
    """Install a FakeClient as the process-wide client; yields a factory."""
    created: list[FakeClient] = []

    def _install(responses: dict[str, Any] | None = None) -> FakeClient:
        client = FakeClient(responses)
        created.append(client)
        monkeypatch.setattr(deps, "get_client", lambda: client)
        # Keep tests fast: no throttling, no retries.
        monkeypatch.setattr(deps, "MIN_REQUEST_INTERVAL_SECONDS", 0.0)
        monkeypatch.setattr(deps, "MAX_RETRIES", 0)
        return client

    yield _install
