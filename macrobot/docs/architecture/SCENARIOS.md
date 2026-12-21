# Architecture — scenarios

The scenario layer is the headline of the package: a CCAR-style stress in
*observable space* (GDP growth, FFR, BBB OAS), propagated through SW → ACM →
EBP, decomposed by each model. This doc explains the data types, the engine,
and how to plug new models in.

## Data types — what a scenario is

Three records, defined in `macrobot.scenarios.base`:

```python
@dataclass
class Scenario:
    name: str
    observables: ObservablePath | None = None
    shocks: dict[model_id, ShockSequence] = {}   # explicit per-model overrides
    config_overrides: dict[model_id, dict] = {}  # parameter perturbations
    metadata: dict = {}
```

- `observables` — `ObservablePath` wraps a `T × M` DataFrame: rows are scenario
  steps (1..H), columns are observable names (`gdp_growth`, `y_3m`, `y_120m`,
  `bbb_spread`, ...). NaN cells mean "don't pin that step." This is the headline
  way a user authors a scenario.
- `shocks[model_id]` — `ShockSequence` wraps a `T × K` DataFrame of structural
  shock innovations. When present, the engine bypasses the back-solve for that
  model and uses these shocks directly.
- `config_overrides[model_id]` — dict of parameter overrides. Applied via
  `dataclasses.replace` to a *cloned* model; the baseline is never mutated.
- `metadata` — free-form. The YAML constructors fill `description` and
  `horizon`; library scenarios add `tags`.

## Constructors

You can build a `Scenario` four ways:

1. **YAML** — `scenarios/examples/*.yaml` + `scenario_from_yaml(path)`. The
   authoring path. See [the YAML schema in
   `scenarios/io.py`](../../src/macrobot/scenarios/io.py).
2. **Library** — `ccar_severely_adverse_2026_analog()` and friends in
   `scenarios/library.py`. Stylized, code-defined.
3. **Fed CCAR** — `load_fed_ccar("severely_adverse", year=2026)` reads the Fed's
   published CSV (with caching).
4. **Programmatic** — build `Scenario(name=..., observables=ObservablePath(frame=...))`
   directly. Tests use this.

## The engine

`macrobot.scenarios.base.run_scenario(scenario, models, *, store=None)` is the
generic per-model engine. For each `(model_id, model)`:

```
1. Clone the model with `config_overrides[model_id]` if any (deep-enough clone).
2. Resolve shocks:
     explicit `shocks[model_id]`  →  use directly
     else                          →  `model.invert(scenario.observables)`
3. Call `model.simulate(shocks)`; tag the resulting Forecast with scenario.name.
4. Append to `store` if provided.
```

The clone is the safety net. Frozen-dataclass configs can't be mutated, so we
build a new config via `dataclasses.replace` and shallow-copy the model. DSGE
caches (`_state`, `_fit`) get invalidated so the next `solve()` picks up the
new parameters.

## The CCAR coordinator

`macrobot.scenarios.ccar.run_ccar_scenario(scenario, *, sw, acm, ebp, store)` is
the specialized fan-out that wires the three priority models in the right order:

```
SW   ── back-solves implied structural shocks from (gdp_growth, inflation, ffr)
   ↓   ── produces SW Forecast (tagged)
ACM  ── back-solves factor state from (y_3m, y_120m) under the scenario curve
   ↓   ── produces ACM Forecast (tagged): y_*, erate_*, tp_*
EBP  ── maps bbb_spread → ebp via `bbb_spread_to_ebp` OLS
       ── runs the probit; produces ebp + recession_prob (tagged)
```

The decoupling matters: SW does the structural story, ACM does the curve
decomposition (expectations vs term premium), EBP does the credit/recession
read. Each model only consumes the observables it can map.

## Per-step back-solving

When a model receives an `ObservablePath`, `invert(obs)` solves *at each step*
for the structural state that best matches the pinned observables (NaN cells
are unconstrained). It's least-squares — minimum-norm when under-determined,
unique when exactly-determined.

Three properties hold by construction:

1. **Pins are honored exactly** when the system is exactly- or
   over-determined at that step.
2. **Identity holds** — for ACM, `y_n = erate_n + tp_n` at every step.
3. **No VAR consistency across steps.** Each step is solved independently; we
   deliberately don't enforce that the implied factor path satisfies the VAR.
   That's because scenarios are *counterfactuals* the VAR wouldn't generate.
   If you want VAR-consistent paths, use `forecast()` instead.

## The implied-shocks output

`ScenarioResult.implied_shocks: dict[model_id, ShockSequence]` exposes what
the back-solver picked. This is the value-add of the engine: same headline
GDP/inflation/FFR path can come from very different structural shock
combinations depending on the model and the override config. The
`scenario_report.scenario_summary` helper scales implied SW shocks to 1-σ
units so cross-shock magnitudes are comparable.

## Adding a new model to the scenario engine

To make a model scenario-aware:

1. Implement `simulate(self, obs_or_shocks) -> Forecast`. Decide whether your
   model consumes `ObservablePath` (most) or `ShockSequence` (DSGE).
2. Decide what observables you can map. ACM maps `y_3m`, `y_120m`, etc. EBP
   maps `bbb_spread`. SW maps `gdp_growth`, `inflation`, `ffr`. If you can't
   map any, your model isn't scenario-aware (most diagnostic credit/recession
   models aren't — that's fine).
3. If your model can back-solve, implement `invert(obs) -> ShockSequence` (or
   the analog state). The default `run_scenario` calls this when explicit
   shocks aren't provided.
4. If your model has parameters worth perturbing in scenarios, document them
   in the config dataclass docstring. Users will reach for them through
   `config_overrides`.

## Authoring scenarios as YAML

The YAML schema and constructor are in
[`macrobot/scenarios/io.py`](../../src/macrobot/scenarios/io.py). Minimal example:

```yaml
name: my_credit_stress
description: credit-led recession with sticky inflation
horizon: 13
observables:
  gdp_growth: [-0.8, -1.5, -1.3, -0.5, ...]
  bbb_spread: [3.0, 5.2, 6.5, 6.3, ...]
config_overrides:
  sw: { crpi: 2.2 }
```

NaN-padding rules: short lists pad with NaN (observables = unconstrained) or
zero (shocks = no perturbation). Longer-than-horizon = error.

The `format_assumptions(scenario)` / `print_assumptions(scenario)` helpers
render a copy-pasteable summary table; the HTTP service `/scenarios/{name}`
endpoint returns the same content as JSON.

## Where to read next

- **[`FORECAST_STORE.md`](FORECAST_STORE.md)** — how scenario tags persist.
- **[`SERVICE.md`](SERVICE.md)** — running scenarios over HTTP.
- Notebook: [`../notebooks/term_structure/01_acm.ipynb`](../notebooks/term_structure/01_acm.ipynb)
  — sees the engine end-to-end on three scenarios.
