# garmin-mcp

An MCP (Model Context Protocol) server that exposes your **Garmin Connect** data
through the official [Garmin Connect Personal API](https://developer.garmin.com/).
It is read-only and stateless: every call is a live pass-through to Garmin, so an
AI assistant can analyze your activities, sleep, HRV, Body Battery, and more in
real time.

Built with the official `garmin-connect-personal-api-python` client and the MCP
Python SDK (`mcp` 2.x). Python 3.12+.

---

## 1. Get a Garmin Personal API key

1. Sign in at [connect.garmin.com](https://connect.garmin.com).
2. Open **Account Settings → Apps and Permissions → Personal API**
   (direct link: <https://connect.garmin.com/app/settings/personalApiToken>).
3. Generate a **Personal API key** and choose an expiry (30/90/180/365 days).
4. Copy the key. It looks like a long opaque string.

> The key is exchanged automatically for a short-lived JWT bearer token and
> cached/refreshed by the client library. You only manage the long-lived key.

## 2. Provide the key

The server resolves the key in this order:

| Priority | Source | How |
| --- | --- | --- |
| 1 | `GARMIN_PERSONAL_API_KEY_FILE` | Path to a file containing the key. If set, it is used **exclusively** (the file must exist; no other sources are tried). |
| 2 | `GARMIN_PERSONAL_API_KEY` | Environment variable holding the key. |
| 3 | Default key file | `~/.config/garmin/connect-personal-api-key` (created by the Garmin CLI tools). |

Recommended (avoids putting secrets on a command line):

```bash
# Option A: environment variable
export GARMIN_PERSONAL_API_KEY="your-key-here"

# Option B: key file (recommended on shared machines)
echo "your-key-here" > ~/.config/garmin/connect-personal-api-key
chmod 600 ~/.config/garmin/connect-personal-api-key
```

## 3. Install & run

```bash
# From this project directory
uv sync                 # create venv + install deps
uv run garmin-mcp       # start the MCP server over stdio
```

The server speaks MCP over **stdio** (the only transport it supports). It is
meant to be launched by an MCP client, not used interactively.

---

## 4. Register with an MCP client

### OpenCode

Add to `~/.config/opencode/opencode.json` (or your project's `opencode.json`):

```json
{
  "mcp": {
    "garmin": {
      "type": "local",
      "command": ["uv", "run", "--directory", "/absolute/path/to/garmin_mcp", "garmin-mcp"],
      "enabled": true,
      "environment": {
        "GARMIN_PERSONAL_API_KEY": "your-key-here"
      }
    }
  }
}
```

### Claude Desktop

Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/garmin_mcp", "garmin-mcp"],
      "env": {
        "GARMIN_PERSONAL_API_KEY": "your-key-here"
      }
    }
  }
}
```

Replace `/absolute/path/to/garmin_mcp` with this project's full path.

---

## 5. Tools

All tools return a JSON object. On failure they return `{"error": ...}`; when
Garmin has no data for a request they return `{"note": ...}`. Responses are
compacted: keys with `null` values are stripped, so an absent key means "no
data". Both error and no-data results are normal outcomes, not crashes.

Dates everywhere accept `YYYY-MM-DD` or relative shortcuts (`today`,
`yesterday`, `day_before_yesterday`, `last_7d`, `last_30d`, `last_Nd`,
`last_Nw`, `last_<weekday>`); see §7.

### Activities

| Tool | Description |
| --- | --- |
| `search_activities` | Search/filter activities by date range (default: last 90 days), type, sub-type. One page by default (`limit`, max 100); set `auto_paginate=true` to fetch more, capped by `max_activities` (default 500). |
| `get_activity` | Full detail for one activity. Trimmed by default; `sections` selects payload: `summary` (default) \| `summary+splits` \| `summary+metadata` \| `summary+splits+metadata` \| `full`. |
| `get_activity_workouts` | Workout steps/set structure for an activity. |
| `list_activity_types` | Activity types/sub-types available to your account (use to discover valid filter keys). |
| `download_activity_file` | Download the original ZIP/FIT file to a local folder; returns the saved path + contents listing. |

### Sleep & wellness

| Tool | Description |
| --- | --- |
| `get_sleep` | Sleep for a single day (full DTO) or a range of daily summaries (default: last 7 days, auto-chunked at 31 days). |
| `get_daily_snapshot` | **Start here.** All daily metrics for one date (default: today) in one payload: summary, sleep, steps, stress, Body Battery, HR, HRV, SpO2, hydration. Individual metric failures are reported inline under `errors` instead of failing the call. Intraday series (HR samples, SpO2 raw readings, Body Battery array) are excluded by default to keep the payload small; `include_series=true` adds them. Summary values are always kept. |
| `get_wellness_range` | Daily metrics over a range (default: last 30 days): `steps` (28-day cap), `stress` (28-day cap), `hydration` (31-day cap), `bodyBattery` (31-day cap), `dailySummary` (366-day cap). Auto-chunked per endpoint cap; per-metric failures reported inline. |
| `get_heart_rate` | Intraday heart-rate samples + summary for one day (default: today). |
| `get_hrv` | HRV for a single day (chart DTO) or daily summaries over a range (default: last 30 days, chunked at 90 days). |

### Body & fitness

| Tool | Description |
| --- | --- |
| `get_weight` | Weight over a range (default: last 90 days, chunked at 364 days), in grams. `include_all=true` keeps `allWeightMetrics` (BMI, body fat, muscle mass, ...) in each daily entry. |
| `get_weight_goals` | Effective weight goals for a range (default: last 90 days). |
| `get_fitness_metrics` | VO2max (daily, chunked at 364 days, default: last 90 days, optional comma-separated `sport` keys) + fitness age. Partial failures reported inline. |

### Nutrition, profile & women's health

| Tool | Description |
| --- | --- |
| `get_nutrition` | Food logs for a day (default: today). Goals and food media are **stripped by default** to keep payloads small; set `include_goals=true` / `include_media=true` to include them. |
| `get_profile` | Profile settings + configured heart-rate zones. |
| `get_menstrual_cycle` | Menstrual cycle summary/day view for a date. **Opt-in** — see below. `include_day_view=true` adds per-day details. |

### Enabling women's health tools

Privacy-sensitive and **disabled by default**. To register the tool, set:

```bash
export GARMIN_MCP_ENABLE_WOMENS_HEALTH=true
```

The tool only appears in `list_tools` when this is set.

---

## 6. Configuration reference

| Env var | Default | Purpose |
| --- | --- | --- |
| `GARMIN_PERSONAL_API_KEY` | — | Personal API key. |
| `GARMIN_PERSONAL_API_KEY_FILE` | — | Path to a file holding the key (used exclusively when set). |
| `GARMIN_MCP_DOWNLOAD_DIR` | `./garmin_downloads` | Default folder for `download_activity_file`. |
| `GARMIN_MCP_ENABLE_WOMENS_HEALTH` | `false` | Opt in to women's-health tools. |
| `GARMIN_MCP_MIN_REQUEST_INTERVAL` | `0.2` | Seconds between consecutive Garmin requests. |
| `GARMIN_MCP_MAX_RETRIES` | `2` | Retries on 429/5xx/network errors. |
| `GARMIN_MCP_RETRY_BACKOFF` | `1.0` | Base backoff seconds (multiplied per attempt). |

> The `GARMIN_MCP_*` knobs are read once at server startup; change them by
> restarting the server.

## 7. Conventions

- **Dates** accept `YYYY-MM-DD` or relative shortcuts: `today`, `yesterday`,
  `day_before_yesterday`, `last_7d`, `last_30d`, `last_Nd`, `last_Nw`,
  `last_<weekday>` (most recent occurrence). Future dates clamp to today.
- **Timestamps** from Garmin are user-local time **without** offset info.
- **Units**: distances in meters, durations in seconds, weights in **grams** as
  returned by the API (86000 = 86 kg), regardless of the unit configured in
  your Garmin profile.
- **Range caps** (28/31/364/366 days depending on endpoint) are enforced by
  transparent auto-chunking and merging — you can ask for a year of steps.
- **Rate limiting**: requests are throttled and retried politely to respect
  Garmin's limits. A `401` triggers at most one bearer-token refresh per call.

## 8. Development

```bash
uv sync --group dev   # install pytest
uv run pytest         # run the test suite (offline, uses a fake client)
```

The tests never touch the network or require credentials; a `FakeClient` is
monkeypatched in via `tests/conftest.py`.

## 9. Notes & limitations

- **Read-only.** The Personal API only exposes `GET` endpoints; this server
  cannot upload activities or change settings.
- **No cache/database.** Every tool call hits Garmin live. Use
  `get_daily_snapshot` to fetch a whole day in one round trip.
- **Key expiry.** If a key expires you'll get a `401` with instructions to
  regenerate it; update the env var/key file and restart the server.
- **Downloads** are written to disk and returned as a path + file listing,
  never as base64 inline.
