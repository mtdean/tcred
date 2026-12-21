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
python3 -m handoffs               # (from any project venv) status of every hand-off
```

Then follow each project's README for its keys and scheduled job. Moving to another machine (data,
keys and jobs are not in git): [`MOVING.md`](MOVING.md). Keys more than one project needs
(FRED, SEC/EDGAR user agent) go in `~/.config/tcred/shared.env`, outside the repo; each project's own
`.env` wins. Nothing secret or confidential is committed: `.env` files, `data/` folders and corp-credit's
loan tapes and watchlists are git-ignored.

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
