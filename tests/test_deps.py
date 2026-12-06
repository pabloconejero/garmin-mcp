"""Tests for deps.call retry/refresh behavior (no network)."""

from __future__ import annotations

import pytest
import requests
from garmin_personal_api import HttpError

from garmin_mcp import deps


class _Token:
    def __init__(self, access_token: str):
        self.access_token = access_token


class _FakeAuth:
    def __init__(self, tokens: list[str]):
        self._tokens = list(tokens)
        self.calls: list[bool] = []

    def obtain_token(self, api_key: str, *, force_refresh: bool = False) -> _Token:
        self.calls.append(force_refresh)
        return _Token(self._tokens.pop(0))


class _FakeClient:
    def __init__(self):
        self.tokens: list[str] = []

    def update_bearer_token(self, bearer_token: str) -> None:
        self.tokens.append(bearer_token)


def _err(status: int) -> HttpError:
    return HttpError(status_code=status, method="GET", url="/x", response_text="")


@pytest.fixture
def wired(monkeypatch):
    """Install fake client/authenticator/key with no throttling or backoff."""
    auth = _FakeAuth(["tok2", "tok3"])
    client = _FakeClient()
    monkeypatch.setattr(deps, "_authenticator", auth)
    monkeypatch.setattr(deps, "_client", client)
    monkeypatch.setattr(deps, "_api_key", "key")
    monkeypatch.setattr(deps, "MIN_REQUEST_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(deps, "RETRY_BACKOFF_SECONDS", 0.0)
    return auth, client


def test_401_refreshes_token_and_retries(wired, monkeypatch):
    monkeypatch.setattr(deps, "MAX_RETRIES", 1)
    auth, client = wired
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise _err(401)
        return "ok"

    assert deps.call(flaky) == "ok"
    assert len(calls) == 2
    assert auth.calls == [True]  # forced refresh
    assert client.tokens == ["tok2"]


def test_401_twice_raises(wired, monkeypatch):
    """A permanent 401 refreshes the token exactly once, then propagates."""
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    auth, _ = wired
    calls = []

    def always_401():
        calls.append(1)
        raise _err(401)

    with pytest.raises(HttpError):
        deps.call(always_401)
    assert len(calls) == 2  # one refresh + one retry; the second 401 propagates
    assert auth.calls == [True]  # refreshed exactly once, regardless of MAX_RETRIES


def test_non_401_http_error_raises_immediately(wired, monkeypatch):
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    auth, _ = wired
    calls = []

    def forbidden():
        calls.append(1)
        raise _err(403)

    with pytest.raises(HttpError):
        deps.call(forbidden)
    assert len(calls) == 1
    assert auth.calls == []


def test_401_without_retry_budget_raises(wired, monkeypatch):
    """A 401 refresh is independent of MAX_RETRIES: even with 0 it refreshes
    once, retries, and only propagates if the refreshed token is rejected."""
    monkeypatch.setattr(deps, "MAX_RETRIES", 0)
    auth, _ = wired
    calls = []

    def unauthorized():
        calls.append(1)
        raise _err(401)

    with pytest.raises(HttpError):
        deps.call(unauthorized)
    assert len(calls) == 2
    assert auth.calls == [True]


def test_401_without_retry_budget_refreshes_and_retries(wired, monkeypatch):
    """MAX_RETRIES=0 must not block the one-shot 401 token refresh."""
    monkeypatch.setattr(deps, "MAX_RETRIES", 0)
    auth, client = wired
    calls = []

    def unauthorized_then_ok():
        calls.append(1)
        if len(calls) == 1:
            raise _err(401)
        return "ok"

    assert deps.call(unauthorized_then_ok) == "ok"
    assert len(calls) == 2
    assert auth.calls == [True]  # forced refresh
    assert client.tokens == ["tok2"]


def test_value_error_not_retried(wired, monkeypatch):
    """Only transient failures are retried; a ValueError propagates immediately."""
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    wired
    calls = []

    def bad_value():
        calls.append(1)
        raise ValueError("bad input")

    with pytest.raises(ValueError):
        deps.call(bad_value)
    assert len(calls) == 1


def test_network_errors_are_retried(wired, monkeypatch):
    """requests.ConnectionError/Timeout count as transient and are retried."""
    monkeypatch.setattr(deps, "MAX_RETRIES", 2)
    wired
    calls = []

    def flaky_network():
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("connection reset")
        if len(calls) == 2:
            raise requests.Timeout("read timed out")
        return "ok"

    assert deps.call(flaky_network) == "ok"
    assert len(calls) == 3
