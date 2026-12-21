# macrobot

Quantitative-macro research bot for buy-side credit/rates work. macrobot:

1. Maintains a curated knowledge base of impactful macro research.
2. Reproduces 14 priority models in a single Python package.
3. Runs them on live FRED data, persists tidy forecasts.
4. Stress-tests via YAML-authored scenarios, decomposes via SW → ACM → EBP.
5. Exposes everything over a small HTTP service that the TCRED dashboard
   (`../situation-monitor`) consumes.

## What's in the box

**Term-structure models** — ACM (Adrian-Crump-Moench), Dynamic Nelson-Siegel,
TIPS breakeven (AACM), Ang-Piazzesi macro-finance ATSM, Wu-Xia shadow rate.

**Credit & recession signals** — Excess Bond Premium (Gilchrist-Zakrajšek), NFCI
(Brave-Butters), Sahm rule, yield-curve probit (Estrella-Mishkin),
distance-to-default (Bharath-Shumway), recession ensemble.

**Structural / forecasting** — Smets-Wouters DSGE, small NK reference,
BVAR-Minnesota, Stock-Watson DFM nowcasting.

**Scenario engine** — Fed CCAR cycles, library scenarios, and user-authored
YAML, all routed through a generic back-solver that fans them out to every
compatible model.

**Synthesis** — cross-model coherence checks + regime view (rates / credit /
recession) that read the store and form a current view.

**HTTP service** — `python -m macrobot.service` exposes the catalog, runs
scenarios on demand, surfaces the store. TCRED consumes this.

## Requirements

- Python ≥ 3.11
- A free [FRED API key](https://fred.stlouisfed.org/docs/api/) for live data
  (tests and notebooks run offline against cached fixtures)

## Quickstart

```bash
# Install
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# FRED API key (never commit)
export FRED_API_KEY=...        # see https://fred.stlouisfed.org/docs/api/

# Sanity check
pytest -q

# Fit a model, run a scenario
python scripts/run_scenario.py --from-yaml scenarios/examples/custom_credit_stress.yaml

# Start the HTTP service
python -m macrobot.service     # 127.0.0.1:8001
```

For an end-to-end walkthrough, open
[`docs/notebooks/00_quickstart.ipynb`](docs/notebooks/00_quickstart.ipynb).

## Where to read

| If you want to ...                          | Read this                                      |
|---------------------------------------------|------------------------------------------------|
| Understand the project rules                | [`CLAUDE.md`](CLAUDE.md)                       |
| See current state + next steps              | [`docs/STATUS.md`](docs/STATUS.md)             |
| Learn how the package is organized          | [`docs/architecture/OVERVIEW.md`](docs/architecture/OVERVIEW.md) |
| Understand a specific model                 | [`docs/notebooks/{family}/`](docs/notebooks/)  |
| Use the Python API                          | [`docs/api/PYTHON_API.md`](docs/api/PYTHON_API.md) |
| Call the HTTP service                       | [`docs/api/SERVICE.md`](docs/api/SERVICE.md)   |
| Wire up the TCRED export                    | [`docs/api/TCRED_CONTRACT.md`](docs/api/TCRED_CONTRACT.md) |
| Author a stress scenario                    | [`docs/architecture/SCENARIOS.md`](docs/architecture/SCENARIOS.md), [example YAML](scenarios/examples/custom_credit_stress.yaml) |
| Build a new model                           | [`docs/architecture/BASE_CLASSES.md`](docs/architecture/BASE_CLASSES.md) |

## Repository layout

```
src/macrobot/          The package: data access, models, scenarios, store, service
  data/                DataSource base + FRED/ALFRED, curve helpers, caching
  models/              One subpackage per family (term_structure, credit, dsge, ...)
  scenarios/           Scenario types, CCAR loader, YAML authoring, coordinator
  forecasts/           Append-only, vintage-stamped parquet forecast store
  synthesis/           Cross-model coherence checks + regime view
  reporting/           TCRED export boundary (versioned artifact)
docs/                  STATUS, architecture notes, API docs, 16 executed notebooks
knowledge/             Paper notes + consolidated learnings (the "crawl" layer)
scenarios/examples/    User-authored YAML stress scenarios
scripts/               Runners (update_forecasts, run_scenario), notebook builders
tests/                 Offline pytest suite (148 tests, cached fixtures, no network)
```

## Development

```bash
ruff check src tests        # lint
mypy src                    # type-check
pytest                      # run the offline test suite
```

Conventions: object-oriented, type-hinted, frozen `dataclass` configs; every
public class/method carries a docstring; estimation routines accept and store a
seed; tests never touch the network.

## Architecture in one paragraph

`data → models → forecast store → scenarios → synthesis → service → TCRED`.
Lower layers never import higher layers. Every model implements the same
lifecycle (`fit / forecast / simulate / reproduce`). Every assumption lives in
a frozen `Config` dataclass so scenarios can perturb a *clone* without touching
the baseline. The forecast store is append-only, vintage-stamped tidy parquet.
macrobot never imports TCRED — TCRED consumes a versioned export.

## Data sources

All public. Cached under `data/cache/` so the repo is offline after first fetch.

- **FRED / ALFRED** — primary hub. Set `FRED_API_KEY` in env.
- **Federal Reserve** — Fed CCAR/DFAST scenario CSVs, the Fed-published EBP series.
- **Atlanta Fed** — Wu-Xia shadow rate (manual download into cache).

See [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) for the full series-ID
inventory and access notes.

## Reproducibility

Every model ships a `reproduce()` method that asserts either an internal
identity or an in-sample diagnostic against a paper-derived target. CI runs all
of them. A failed `reproduce()` is louder than a typical test failure because
it tracks a literature-anchored target — "the paper says this should be ~X."

Notebooks are runnable end-to-end against the cached FRED data; rebuilding any
of them is one command (`python scripts/_build_notebook_{name}.py`).

## License

Internal research code. No license declared.

## Status

As of 2026-06: 14 priority models implemented + reproduction-checked, scenario
engine fully wired (SW → ACM → EBP), HTTP service live, 16 documentation
notebooks executed offline against cached FRED data. See
[`docs/STATUS.md`](docs/STATUS.md) for the live state.
