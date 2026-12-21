# tcred-data

The data service behind the TCRED dashboard (`../situation-monitor`). It fetches every feed, enriches
and derives what needs deriving, and writes one SQLite store the dashboard reads. The dashboard never
fetches anything itself; this project never serves pages.

```
tcred-data (this)                                  situation-monitor (dashboard)
  fetchers: FRED, markets, EDGAR/ABS, BDC, global,    reads the store; API + React UI;
  RSS + Gmail newsletters, regulatory, plugins …      desks, digest, briefings, alerts, movers
  enrichment: Claude relevance + summaries, dedup
  derived: recession probits, EBP, CFSI, …
        │ writes                                         ▲ reads (+ its own app tables)
        └──────────────► data/monitor.db  ───────────────┘   contract: handoffs.store (`tcred_store`)
  control API 127.0.0.1:8001  ◄── REFRESH buttons and refresh endpoints (data/data_service.py there)
```

## Run

```bash
../scripts/setup_all.sh tcred-data      # .venv, dependencies, handoffs (from the monorepo root)
scripts/install_launchd.sh              # always-on service: com.tcred.data (scheduler + control API)
.venv/bin/tcred-data jobs               # job ids and refresh actions
.venv/bin/tcred-data run fred           # run one job now, in this process (recorded in job_runs)
.venv/bin/tcred-data action fred_refresh
.venv/bin/tcred-data serve              # foreground, instead of launchd
```

Logs: `logs/data.log` (rotating) and `logs/data.{out,err}.log` (launchd). Keys come from this
project's optional `.env`, then `~/.config/tcred/shared.env` (FRED, SEC user agent, Anthropic, Gmail).

## Layout

| path | what |
|---|---|
| `src/tcreddata/` | one module per source (`fred.py`, `bdc.py`, `global_europe.py`, …), enrichment (`classifier.py`, `summarizer.py`, `article_dedup.py`), derived series (`indicators.py`) |
| `src/tcreddata/scheduler.py` | the ingest schedule (cadences in `config/data_sources.yaml` `refresh_intervals`) |
| `src/tcreddata/sources.py` | pluggable-source registry; `publish_catalog()` writes `source_catalog` for the dashboard |
| `src/tcreddata/actions.py`, `manual_jobs.py`, `service.py` | the control API: synchronous refresh actions and background jobs |
| `src/tcreddata/store.py` | upserts and job bookkeeping on the shared store (schema: `../handoffs/src/handoffs/store.py`) |
| `plugins/` | drop-in sources (`corpcredit.py` reads corp-credit's export); guide in `plugins/README.md` |
| `config/` | `feeds.yaml`, `data_sources.yaml` (FRED series, tickers, EDGAR, cadences, publisher tiers) |
| `scripts/` | launchd install, history backfills (`backfill_history.sh`), one-off reparse/retag scripts |
| `data/` (git-ignored) | `monitor.db` + nightly `backups/`, `cache/`, `sifma_drops/`, `kbra/presales/` |

## The store contract

`handoffs.store` (monorepo root) holds the schema, the connection settings both processes use (WAL,
30 s busy wait) and who writes what: this service writes the data tables; the dashboard writes only
its app tables (digests, briefings, desk runs, watchlists, alert events) and the article triage
columns; `meta` and `job_runs` are shared, each side writing its own keys and job ids. Adding tables
or columns is free; a breaking change bumps `STORE_SCHEMA_VERSION`'s major. The dashboard's DATA
modal validates the store and shows whether this service is reachable.

## Tests

```bash
.venv/bin/python -m pytest -q
```
