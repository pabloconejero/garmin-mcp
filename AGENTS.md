# AGENTS.md

Read-only MCP server exposing Garmin Connect data via the Garmin Connect
Personal API. Single package (`src/garmin_mcp`), Python 3.12+, managed with uv.
Stdio transport only; launched by an MCP client, never interactively.

## Commands

```bash
uv sync --group dev     # dev group adds pytest
uv run pytest           # full suite: offline, no credentials, ~1s
uv run pytest tests/test_tools.py -k name   # focused run
uv run garmin-mcp       # start the server (stdio)
```

No linter, typechecker, or CI is configured (`.ruff_cache` exists but there is
no ruff config) — don't assume any is enforced.

## Architecture

- `server.py` — entry point. Builds `MCPServer` imported from
  `mcp.server.mcpserver` (mcp 2.x path — **not** the older
  `mcp.server.Server`), registers tools, wraps each with `strip_none`.
- `tools/*.py` — one module per domain; tools are plain sync functions whose
  docstrings become the model-facing tool descriptions.
- `deps.py` — lazy client singleton. **All** Garmin HTTP must go through
  `deps.call(fn, ...)` (throttling, bounded retries on 429/5xx, one-shot 401
  token refresh). Never call the client directly from a tool.
- `ranges.py` — date parsing (incl. `last_7d`-style shortcuts) and
  `chunk_ranges` for Garmin's per-endpoint day caps.
- `shaping.py` — `strip_none`, `normalize_response` (204 → `{"note": ...}`),
  `to_tool_error`, chunk merging, activity trimming.

Tool result contract: `{"error": ...}` on failure, `{"note": ...}` when Garmin
has no data — both are valid return values, not exceptions.

## Adding a tool

1. Plain function in the right `tools/<domain>.py`; wrap HTTP in `deps.call`.
2. Register it in the `registered` list in `server.py`.
3. Add a default entry to `FakeClient._defaults` in `tests/conftest.py`.
   `FakeClient` only exposes methods that exist on the real
   `GarminPersonalApiClient`, so a typo'd client method fails loudly — keep it
   that way.
4. Privacy-sensitive tools stay opt-in via env var (see
   `GARMIN_MCP_ENABLE_WOMENS_HEALTH` in `tools/womens_health.py`).

## Gotchas

- Version is duplicated: bump both `pyproject.toml` `[project].version` and
  `MCPServer(version=...)` in `server.py`.
- `GARMIN_MCP_*` knobs are read at import time in `deps.py` (module-level
  constants), so they need a server restart to change; tests monkeypatch the
  module attributes instead of env vars.
- The client library's PyPI name is `garmin-connect-personal-api-python` but
  its import name is `garmin_personal_api`.
- `garmin-personal-api-swagger.json` (repo root) is the Garmin API OpenAPI
  spec — consult it for endpoint paths and caps when adding tools.
- Tests must stay offline and credential-free; never add tests that need real
  Garmin data.
- Units are whatever the API returns: meters, seconds, and weights in **grams**
  (86000 = 86 kg) regardless of the user's Garmin profile units.
