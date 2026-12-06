"""Lazy singletons for the Garmin client + authenticator, and request politeness."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import requests
from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator, resolve_api_key

# Politeness: minimum seconds between consecutive Garmin requests and retry policy.
MIN_REQUEST_INTERVAL_SECONDS = float(os.environ.get("GARMIN_MCP_MIN_REQUEST_INTERVAL", "0.2"))
MAX_RETRIES = int(os.environ.get("GARMIN_MCP_MAX_RETRIES", "2"))
RETRY_BACKOFF_SECONDS = float(os.environ.get("GARMIN_MCP_RETRY_BACKOFF", "1.0"))

# HTTP statuses worth retrying (rate limit + transient server errors). Anything
# else (4xx client errors, decoding errors, bugs) must propagate immediately.
_RETRIABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_client: GarminPersonalApiClient | None = None
_authenticator: PersonalApiAuthenticator | None = None
_api_key: str | None = None
_lock = threading.Lock()
_last_request_at = 0.0


def _throttle() -> None:
    """Sleep so consecutive requests are at least MIN_REQUEST_INTERVAL_SECONDS apart."""
    global _last_request_at
    with _lock:
        now = time.monotonic()
        wait = MIN_REQUEST_INTERVAL_SECONDS - (now - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.monotonic()


def get_client() -> GarminPersonalApiClient:
    """Return the process-wide Garmin client, creating it on first use.

    Resolves the Personal API key (env var GARMIN_PERSONAL_API_KEY or key file),
    exchanges it for a cached/auto-refreshed JWT bearer token.
    """
    global _client, _authenticator, _api_key
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        api_key = _resolve_api_key()
        auth = PersonalApiAuthenticator()
        token = auth.obtain_token(api_key)
        _authenticator = auth
        _api_key = api_key
        _client = GarminPersonalApiClient(token.access_token)
        return _client


def _resolve_api_key() -> str:
    """Resolve the Personal API key, honoring GARMIN_PERSONAL_API_KEY_FILE.

    Falls back to the library default (env var GARMIN_PERSONAL_API_KEY, then
    ~/.config/garmin/connect-personal-api-key). An explicitly configured key
    file must exist; no fallback sources are tried in that case.
    """
    key_file = os.environ.get("GARMIN_PERSONAL_API_KEY_FILE", "").strip()
    if key_file:
        return resolve_api_key(key_file=Path(key_file).expanduser())
    return resolve_api_key()


def call(fn, /, *args: Any, **kwargs: Any) -> Any:
    """Invoke a Garmin client method with throttling and bounded retries.

    Only transient failures are retried: HTTP 429/500/502/503/504 and network
    errors (requests.ConnectionError/Timeout), up to MAX_RETRIES times with
    backoff. Any other exception propagates immediately without retrying.

    A 401 refreshes the cached bearer token at most once per call,
    independently of MAX_RETRIES (the refresh does not consume retry budget);
    if the refreshed token is rejected again the error is raised.
    """
    from garmin_personal_api import HttpError

    refreshed = False
    attempts = 0
    while True:
        _throttle()
        try:
            return fn(*args, **kwargs)
        except HttpError as exc:
            if exc.status_code == 401 and not refreshed:
                refreshed = True
                _refresh_token_once()
                continue
            if exc.status_code in _RETRIABLE_STATUS_CODES and attempts < MAX_RETRIES:
                attempts += 1
                time.sleep(RETRY_BACKOFF_SECONDS * attempts)
                continue
            raise
        except (requests.ConnectionError, requests.Timeout):
            if attempts < MAX_RETRIES:
                attempts += 1
                time.sleep(RETRY_BACKOFF_SECONDS * attempts)
                continue
            raise


def _refresh_token_once() -> None:
    """Exchange the Personal API key for a fresh JWT and swap it into the client."""
    global _client, _authenticator, _api_key
    with _lock:
        if _client is None or _authenticator is None or _api_key is None:
            raise RuntimeError("client is not initialized")
        token = _authenticator.obtain_token(_api_key, force_refresh=True)
        _client.update_bearer_token(token.access_token)
