# ARCHITECTURE

Design goal: **one set of abstractions, reused across every model family.** Adding a
model should mean subclassing, not copy-pasting. Adding a data source should mean
implementing one interface.

## Package layout

```
src/macrobot/
├── config.py             # global settings, paths, env (FRED_API_KEY)
├── data/                 # data access layer
│   ├── base.py           # DataSource ABC, Series/Panel containers
│   ├── fred.py           # FRED + ALFRED (vintage) client
│   ├── treasury.py       # Treasury par/zero curves
│   ├── bls.py            # BLS employment / CPI
│   ├── bea.py            # BEA national accounts
│   └── fredmd.py         # FRED-MD / FRED-QD standardized panels
├── models/               # model layer
│   ├── base.py           # MacroModel ABC, ModelConfig, FitResult, Forecast
│   ├── term_structure/   # ACM, dynamic Nelson-Siegel
│   ├── credit/           # excess bond premium, spread decomposition
│   └── dsge/             # Smets-Wouters-class NK model
├── forecasts/            # output layer
│   ├── store.py          # ForecastStore (append-only, vintage-stamped)
│   └── registry.py       # ModelRegistry (discover/instantiate models)
├── scenarios/            # stress layer
│   └── base.py           # ShockPath, StressScenario
└── reporting/            # consumer-facing layer
    └── tcred.py          # versioned export to TCRED
```

## Core abstractions

### `DataSource` (data/base.py)
One interface for every provider. Responsibilities: fetch a series/panel, cache it,
and (where supported) fetch a specific **vintage**.

```python
class DataSource(ABC):
    @abstractmethod
    def get_series(self, series_id: str, *, start=None, end=None,
                   vintage: date | None = None) -> Series: ...
    @abstractmethod
    def get_panel(self, series_ids: Sequence[str], **kw) -> Panel: ...
```
Transforms (log-diff, standardize, annualize) live in `data/transforms.py` and are
shared — never re-implemented per model.

### `MacroModel` (models/base.py)
Every model implements the same lifecycle so the registry, store, and scenario engine
treat them uniformly.

```python
class MacroModel(ABC):
    config: ModelConfig          # dataclass of assumptions / priors / params
    paper: PaperRef              # citation of what it reproduces

    @abstractmethod
    def required_series(self) -> list[str]: ...
    @abstractmethod
    def fit(self, data: Panel) -> "MacroModel": ...
    @abstractmethod
    def forecast(self, horizon: int) -> Forecast: ...
    def simulate(self, shocks: "ShockPath") -> Forecast: ...   # default = scenario hook
    def reproduce(self) -> ReproReport: ...                    # checks vs. paper target
```

- `ModelConfig` is a frozen dataclass → assumptions are explicit and perturbable. A
  scenario perturbs a *copy* of the config; the baseline is never mutated.
- `Forecast` is a tidy structure: `{variable, horizon, point, lower, upper, vintage,
  run_ts, model_id}`. This is the lingua franca between models, store, scenarios, and
  TCRED.
- `reproduce()` returns a `ReproReport` (target, achieved, tolerance, pass/fail) — this
  is what the reproduction test asserts on.

### `ForecastStore` (forecasts/store.py)
Append-only, vintage-stamped persistence (parquet under `data/forecasts/`). Query by
model / variable / vintage. Never overwrites; corrections are new rows.

### `ModelRegistry` (forecasts/registry.py)
Maps `model_id → MacroModel` class so `/update-forecasts` can iterate all registered
models generically.

### `StressScenario` (scenarios/base.py)
A named set of `ShockPath`s (paths for exogenous drivers/shocks). `StressScenario.run()`
clones each compatible model's config, applies the shock, calls `simulate()`, and writes
results to the store tagged with the scenario name.

### Reporting (reporting/tcred.py)
Reads the store, reconciles to the TCRED export schema, writes a versioned artifact.
`macrobot` never imports TCRED; TCRED reads the artifact. See `CLAUDE.md` §7.

## Dependency direction
```
data  →  models  →  forecasts/store
                 ↘  scenarios  ↘
                              reporting → (artifact) → TCRED
```
Lower layers never import higher layers. `reporting` is the only outward-facing edge.
