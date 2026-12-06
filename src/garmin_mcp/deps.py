"""Lazy singletons for the Garmin client + authenticator, and request politeness."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator, resolve_api_key

# Politeness: minimum seconds between consecutive Garmin requests and retry policy.
MIN_REQUEST_INTERVAL_SECONDS = float(os.environ.get("GARMIN_MCP_MIN_REQUEST_INTERVAL", "0.2"))
MAX_RETRIES = int(os.environ.get("GARMIN_MCP_MAX_RETRIES", "2"))
RETRY_BACKOFF_SECONDS = float(os.environ.get("GARMIN_MCP_RETRY_BACKOFF", "1.0"))

_client: GarminPersonalApiClient | None = None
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
    global _client
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        api_key = _resolve_api_key()
        token = PersonalApiAuthenticator().obtain_token(api_key)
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
    """Invoke a Garmin client method with throttling and one retry on transient errors."""
    from garmin_personal_api import HttpError

    last_exc: BaseException | None = None
    for attempt in range(MAX_RETRIES + 1):
        _throttle()
        try:
            return fn(*args, **kwargs)
        except HttpError as exc:
            last_exc = exc
            if exc.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue
            raise
        except Exception as exc:  # network errors, JSON decode errors
            last_exc = exc
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue
            raise
    raise last_exc  # unreachable, keeps type-checkers happy
