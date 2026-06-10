# Architecture — overview

> Read this before any per-area architecture doc. It maps the layers and the
> rules that keep them honest. The per-area docs (`BASE_CLASSES.md`,
> `FORECAST_STORE.md`, `SCENARIOS.md`, `SYNTHESIS.md`, `SERVICE.md`) drill into
> a single subsystem each.

## Mission, restated for engineers

macrobot is three things in one package: a **library** of reproducible
quantitative-macro models, an **engine** that runs them on live FRED data and
through stress scenarios, and a **service** that hands the resulting tidy
forecasts to TCRED. The package boundaries enforce that separation; the data
contract is the parquet `ForecastStore` plus the small Pydantic schema in
`macrobot.service.schemas`.

## Package layout

```
src/macrobot/
├── config.py            global settings, env (FRED_API_KEY, paths)
├── data/                data access layer
│   ├── base.py          DataSource, Series, Panel
│   ├── fred.py          FRED client + per-series cache under data/cache/
│   ├── curves.py        CMT panel → monthly maturity grid
│   └── transforms.py    log-diff, standardize, FRED-MD tcodes
├── estimation.py        shared OLS / probit / Kalman likelihood / ROC AUC
├── solvers.py           linear-RE solver (gensys + numpy fallback), IRF helpers
├── models/              one MacroModel per file; subclasses below
│   ├── base.py          MacroModel ABC, ModelConfig, Forecast, ReproReport
│   ├── term_structure/  ACM, DNS, breakeven, Ang-Piazzesi, shadow rate
│   ├── credit/          EBP, NFCI, Sahm, yield-curve probit, DD, ensemble
│   ├── dsge/            Smets-Wouters, small NK
│   ├── macro/           BVAR-Minnesota
│   └── nowcasting/      Stock-Watson DFM
├── forecasts/
│   ├── store.py         ForecastStore (append-only parquet, vintage-stamped)
│   └── registry.py      maps model_id → MacroModel class
├── scenarios/
│   ├── base.py          Scenario, ObservablePath, ShockSequence, run_scenario
│   ├── ccar.py          SW → ACM → EBP coordinator
│   ├── fed_ccar.py      Fed CCAR/DFAST CSV ingest
│   ├── library.py       built-in stylized scenarios
│   ├── io.py            YAML constructors + assumption pretty-printer
│   └── report.py        per-scenario CSV + chart writer
├── synthesis/           cross-model coherence + regime view
├── service/             FastAPI HTTP boundary for TCRED
│   ├── app.py           create_app() with all routes
│   ├── discovery.py     Catalog: yaml + library + Fed scenario sources
│   ├── engine.py        lazy SW/ACM/EBP singleton
│   ├── schemas.py       Pydantic wire schemas
│   └── __main__.py      `python -m macrobot.service`
└── reporting/
    └── tcred.py         versioned tidy export to TCRED
```

## Layers and the rule between them

```
data  →  models  →  forecasts/store
                 ↘  scenarios  ↘
                              synthesis → service → (HTTP) → TCRED
                              reporting → (artifact) → TCRED
```

**Lower layers never import higher layers.** That keeps the dependency graph a
DAG. macrobot itself never imports TCRED (per CLAUDE.md §7). The reporting +
service layers are the only outward-facing edges.

The five hard rules:

1. **Data goes through `DataSource`.** Models never call `requests.get`. The
   FRED layer caches under `data/cache/` so models are offline after first fetch.
2. **Every model is a `MacroModel` subclass.** Uniform lifecycle
   (`required_series` → `fit` → `forecast` / `simulate` / `reproduce`). The
   registry, store, scenario engine, and HTTP service can iterate models
   generically because of this.
3. **Assumptions are frozen dataclasses.** `ModelConfig` subclasses are
   `@dataclass(frozen=True)`. Scenarios perturb *copies* via
   `dataclasses.replace`; baselines never mutate.
4. **`Forecast` is the lingua franca.** Tidy rows
   `{model_id, scenario, variable, horizon, point, lower, upper, vintage, run_ts}`.
   The store, scenarios, synthesis, and the HTTP service all consume/produce that
   shape.
5. **History is append-only.** The forecast store never overwrites — corrections
   are new rows with a later `run_ts`. The TCRED export takes the latest-cut
   slice.

## Cross-cutting concerns

- **Determinism.** Estimation routines accept and store a seed. Tests pin
  vintages.
- **Reproduction targets.** Every model ships a `reproduce()` that asserts an
  internal identity or an in-sample diagnostic against a paper-derived target.
  CI runs these.
- **Vintage tracking.** Forecasts carry the data vintage they were computed
  against, so TCRED can show "as of YYYY-MM-DD."
- **No magic numbers.** Anything you might want to perturb lives in a config
  dataclass.

## Where to read next

- **[`BASE_CLASSES.md`](BASE_CLASSES.md)** — the `MacroModel` lifecycle in detail:
  fit, forecast, simulate, invert, reproduce.
- **[`FORECAST_STORE.md`](FORECAST_STORE.md)** — parquet schema, query
  semantics, append/latest patterns.
- **[`SCENARIOS.md`](SCENARIOS.md)** — `Scenario` / `ObservablePath` /
  `ShockSequence`, the `run_scenario` engine, and how CCAR-style stresses fan
  out through models.
- **[`SYNTHESIS.md`](SYNTHESIS.md)** — cross-model coherence checks and the
  `regime_view` aggregator.
- **[`SERVICE.md`](SERVICE.md)** — the FastAPI service: lazy engine, dependency
  injection, CORS, and the editor-stub URL schema.
