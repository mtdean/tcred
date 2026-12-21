# `<TCRED>`

> A self-hosted, Bloomberg-terminal–styled dashboard for **macro, credit and structured finance**. One
> local server, reachable from any device on your home network. Part of the [`tcred`](../README.md)
> monorepo.

![Home](docs/screenshots/home.png)

The dashboard **reads**; it never fetches. Every feed (FRED, markets, EDGAR/ABS, BDC filings, global
data, news and newsletters) is pulled by the data service [`../tcred-data`](../tcred-data/README.md) into
one SQLite store, and macrobot's forecasts and corp-credit's series reach that store through it. This
project serves the API and the React app over that store, and runs the analysis on top: movers, alerts,
the AI desks, the morning digest and the weekly briefing.

```
tcred-data (fetch, enrich) ──writes──▶ tcred-data/data/monitor.db ──reads──▶ situation-monitor (this)
        ▲ control API :8001 ◀── REFRESH buttons                     FastAPI :8000 → API + React app
```

## Quickstart

From the monorepo root:

```bash
scripts/setup_all.sh                        # every project's venv (or: scripts/setup_all.sh tcred-data situation-monitor)
tcred-data/scripts/install_launchd.sh       # the data service: always on, pulls every feed on first start
situation-monitor/scripts/setup.sh          # dashboard: deps, keys → .env, frontend build, store check
situation-monitor/scripts/install_service.sh  # always-on server on :8000 (+ the daily gh-pages publish)
```

Open **http://localhost:8000**, or `http://<lan-ip>:8000` from a phone or iPad on the same Wi-Fi
(`ipconfig getifaddr en0`; add it to the Home Screen for an app-like launcher). `scripts/run.sh` runs the
server in the foreground instead. A few EDGAR datasets (ABS prospectuses and pricing, BDC holdings) only
fetch a recent window on schedule; `tcred-data/scripts/backfill_history.sh` pulls their history (30–90 min).

**Keys.** Shared keys live once in `~/.config/tcred/shared.env` (outside the repo); this project's `.env`
overrides them. The dashboard itself needs only `ANTHROPIC_API_KEY` (desks, digest, briefings, analyst
chat). Optional: `GMAIL_ADDRESS` + `GMAIL_APP_PASSWORD` to email the weekly briefing, `NTFY_TOPIC` for
phone push alerts. FRED, SEC and newsletter keys belong to the data service. See `.env.example`.

Requirements: Python 3.11+ (built on 3.14), Node 18+ to build the frontend, macOS (launchd) or Linux
(systemd user unit). Single user, no auth: **LAN only**, never expose it to the internet.

## Pages

| page | what's on it |
|---|---|
| **Home** | what changed since the previous business day (new prints ranked by surprise), deals and filings this week, the AI digest (AM/PM, archived) with desk views, HY OAS, Treasury forward curve |
| **News** | scored feed (Claude 1–5) from RSS and Gmail newsletters; category and source chips, near-duplicate stories collapsed, read/saved state, full-text search, feed health |
| **Markets** | snapshot of credit ETFs, rates, vol and equity proxies with sparklines; spread charts with percentile chips |
| **Macro** | recession-risk ensemble, financial-stress gauges, labour, rates and conditions panels, Fed plumbing, consumer stress; freshness chip on every series ([`docs/INDICATORS.md`](docs/INDICATORS.md)) |
| **Forecasts** | macrobot's ensemble: credit stance, spread outlook fans, rates and macro paths, **Stress Lab** (macro shock → spreads, losses, returns), ABF playbook, consumer watch, **Household Squeeze** (pick a scenario: mild / moderate / GFC-like or any Stress Lab preset), Fed and earnings commentary, call history |
| **Global** | 21-economy credit-cycle heatmap, macrobot's cycle watch (phase, triggers, paths), credit-gap clock, regional spreads, lending conditions, European securitisation |
| **Private Credit** | floating-rate coverage, interest coverage by firm size, CRE, BDC sector marks, non-accrual trend, industry aggregates, per-BDC table |
| **Regulatory** | Federal Register and agency feeds, Claude relevance scoring on demand |
| **Analyst** | the desk briefing (seven desks + an evaluator; weekly on schedule or GENERATE on demand) and a tool-use chat against it |
| **Watchlists** | saved searches across news, EDGAR and regulatory items, with "new since last viewed" |
| **Lookup** | one company across BDC holdings (marks over time, who holds it), EDGAR filings and news |

| Forecasts | Global |
|---|---|
| ![Forecasts](docs/screenshots/forecasts.png) | ![Global](docs/screenshots/global.png) |
| **Private Credit** | **Macro** |
| ![Private Credit](docs/screenshots/private-credit.png) | ![Macro](docs/screenshots/macro.png) |

## What runs on its own

The dashboard's scheduler runs only analysis jobs (the data service has its own feed schedule). Every
run is recorded in `job_runs` and shown in the DATA modal (status bar).

| job | when | Claude? |
|---|---|---|
| `movers` | every 30 min | no: stamps new metric prints for Home's "what changed" |
| `alerts` | hourly | no: evaluates `config/alerts.yaml`, pushes via ntfy if `NTFY_TOPIC` is set |
| `daily_brief` | 07:05 daily | yes: the AM digest, written by the desks (Opus; plain Sonnet digest if they fail) + optional push |
| `weekly_briefing` | Monday 07:30 | yes, ~$1.40: seven desks + evaluator (Opus), emailed if Gmail is set |
| `log_trim` | 03:15 | no |

Times are local and set in `config/dashboard.yaml`. If the Mac is asleep (or the server down) when the
digest or briefing is due, it runs on wake, within `catch_up_hours` (digest 4h so it stays the AM
digest; briefing 24h); runs started this way show as `catch-up` in the job history.

The data service spends tokens on its own too: every hour it fetches news and newsletters and has
Claude (Sonnet) score and summarise the new articles (`news_feeds_minutes` in
`../tcred-data/config/data_sources.yaml`; 0 turns it off), and ABS prospectus parsing falls back to
Claude for tables it can't read. Everything else is behind a button: GENERATE (digest, briefing), the
analyst chat, SCORE (Regulatory), PARSE (KBRA presales), and REFRESH on **News**. REFRESH on other pages
only asks the data service to re-pull, at no token cost.

## Configuration

| file | what |
|---|---|
| `.env` | keys (above); `TCRED_DATA_URL` if the data service isn't on 127.0.0.1:8001 |
| `config/dashboard.yaml` | digest and briefing schedules, push and email switches, catch-up windows |
| `config/alerts.yaml` | push-alert rules, quiet hours, daily cap |
| `../tcred-data/config/` | feeds, FRED series, tickers, cadences (read here read-only for labels and panels) |

## Running it

```bash
scripts/install_service.sh                                          # install / reinstall + start
launchctl kickstart -k gui/$(id -u)/com.situationmonitor.server     # restart after backend changes
cd frontend && npm run build                                        # after UI changes (no restart needed)
tail -f logs/monitor.log logs/server.err.log                        # app log, launchd stderr
```

Linux: `systemctl --user restart situation-monitor`. A second launchd job,
`com.situationmonitor.publish`, rebuilds a static snapshot of the dashboard on the `gh-pages` branch
daily at 07:00 (`scripts/publish_gh_pages.sh`; Lookup and the refresh buttons are hidden there).

More: [`docs/OPERATIONS.md`](docs/OPERATIONS.md) (digests, briefings and desks, watchlists, alerts,
static publish, troubleshooting) · [`docs/API.md`](docs/API.md) (every endpoint, generated) ·
interactive API docs at `http://localhost:8000/docs`.

## Development

```bash
cd backend && .venv/bin/python -m pytest -q        # ~500 tests; never touch the live store or real keys
cd frontend && npx tsc -b && npm run build          # type-check + build
cd backend && .venv/bin/python ../scripts/gen_api_doc.py   # regenerate docs/API.md after endpoint changes
```

`backend/tests/conftest.py` points `MONITOR_DB_PATH` at a temp file and `TCRED_SHARED_ENV` at a missing
one before anything imports. `tests/test_boundary.py` enforces the split: the dashboard writes only its
own app tables and the article triage columns; new data sources go in `../tcred-data`.

```
backend/   main.py (API + built app) · api/routes.py · cache/db.py (store access) · data/ (read side,
           analysis, desks, digest, scheduler, data_service client) · tests/
frontend/  React 19 + TypeScript + Vite · React Query · Recharts · Radix · src/{pages,components,lib}
config/    dashboard.yaml · alerts.yaml
scripts/   setup.sh · run.sh · install_service.sh · publish_gh_pages.sh · gen_api_doc.py
docs/      INDICATORS.md · ABS_SPREADS.md · OPERATIONS.md · API.md · screenshots/
```

## Notes and limitations

- **BDC data is partial by nature.** About a third of BDCs report a non-accrual figure in machine-readable
  form; the rest show "—" and are left out of the average, not counted as 0%. Lien mix shows only when at
  least half a fund's holdings name their lien. Parsing details: [`../tcred-data`](../tcred-data/README.md#bdc-data).
- Freshness chips use each series' publication rhythm; daily series published weekly (the Fed's dollar
  index) are tagged `release: weekly` in the data service's config.
- Some news sites block automated fetching or have no RSS; the feed-health modal lists them.
- Display name is `<TCRED>`; folder names and the launchd labels (`com.situationmonitor.*`) are
  functional only.

## License

MIT © 2026 Tucker Dean (no LICENSE file is committed yet)
