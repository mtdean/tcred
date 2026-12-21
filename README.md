# tcred

Macro, credit and structured-finance research tools: the dashboard plus the projects that feed it. Each
folder is its own Python project with its own `pyproject.toml`/requirements, venv and scheduled job. No
project imports another; they hand each other files, and `handoffs/` defines those files.

| folder | what it is | venv | scheduled job |
|---|---|---|---|
| [`tcred-data/`](tcred-data/README.md) | TCRED's data service: every feed (FRED, markets, EDGAR/ABS, BDC, global, news + newsletters, plugins), enrichment, derived indicators → the SQLite store | `tcred-data/.venv` | always-on (`com.tcred.data`) |
| [`situation-monitor/`](situation-monitor/README.md) | TCRED dashboard: FastAPI + React over the store (desks, digest, briefings, alerts, Global tab); never fetches | `situation-monitor/backend/.venv` | always-on server; gh-pages publish |
| [`macrobot/`](macrobot/README.md) | quant-macro research bot: forecasts, regime, scenarios, cross-country models | `macrobot/.venv` | weekdays 07:00 |
| [`corp-credit/`](corp-credit/README.md) | corporate-credit warehouse (Parquet + DuckDB) and loan-level loss engine | `corp-credit/.venv` | daily 02:30 |
| [`oil-and-gas/`](oil-and-gas/README.md) | public oil & gas data from every state regulator, BSEE, FracFocus and EIA, for well-level underwriting | `oil-and-gas/.venv` | monthly, 5th 02:30 |
| [`handoffs/`](handoffs/README.md) | contracts for the files the projects hand each other (stdlib only) | installed into the others | — |

```
macrobot ──tcred bundle──────────────────────────────▶ tcred-data ──store (SQLite)──▶ situation-monitor
macrobot ──scenario paths──▶ corp-credit ──tcred_series.json──▶ tcred-data
```

## Setup

```bash
scripts/setup_all.sh              # every project: venv, dependencies, handoffs (editable)
scripts/setup_all.sh corp-credit  # just one
```

On a fresh machine, bring things up in data-flow order: **keys** (below), **tcred-data** (its first
start pulls every feed), **situation-monitor** (the dashboard), then **macrobot**, **corp-credit** and
**oil-and-gas**, whose scheduled jobs refresh the files the others read. Each project's README has its
scheduled job's install command; [`MOVING.md`](MOVING.md) covers copying data from an old machine.

**Keys.** Keys more than one project uses (FRED, SEC/EDGAR user agent, Anthropic, Gmail) live once in
`~/.config/tcred/shared.env`, outside the repo; every project reads it, and a project's own `.env`
overrides it for that project. Nothing secret or confidential is committed: `.env` files, `data/`
folders and corp-credit's loan tapes and watchlists are git-ignored.

**Is everything running?**

```bash
situation-monitor/backend/.venv/bin/python -m handoffs   # every hand-off: present, fresh, on contract
curl -s 127.0.0.1:8001/health                            # the data service
launchctl list | grep -E 'tcred|situationmonitor|macrobot|corpcredit|ogdata'
```

The dashboard's DATA chip (status bar) shows the same: the data service, the store, each hand-off and
every source's freshness.

## Tests

```bash
(cd tcred-data && .venv/bin/python -m pytest -q)
(cd situation-monitor/backend && .venv/bin/python -m pytest -q)
situation-monitor/backend/.venv/bin/python -m pytest -q handoffs/tests
macrobot/.venv/bin/python -m pytest -q macrobot/tests
corp-credit/.venv/bin/python -m pytest -q corp-credit/tests
oil-and-gas/.venv/bin/python -m pytest -q oil-and-gas/tests
```

History: each project was its own repository until 2026-12-20; their full histories were merged in
with `git subtree add`.
