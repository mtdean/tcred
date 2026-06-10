# Build-a-Model Checklist (Definition of Done)

A model graduates from `experimental` only when every box is checked.

## Before coding
- [ ] A deep paper note exists (`knowledge/papers/<slug>.md`) with a **results-to-reproduce**
      target and an explicit **tolerance**.
- [ ] The data series, sample, frequency, and transforms are identified and available.

## Implementation
- [ ] Lives in the correct family under `models/<family>/`, subclasses the model base class.
- [ ] All assumptions/priors/params are fields on a **frozen config dataclass** — no magic
      numbers in method bodies.
- [ ] Reuses shared data loaders and transforms; nothing shared is copy-pasted.
- [ ] Implements the full lifecycle: `required_series`, `fit`, `forecast`, `reproduce`
      (and `simulate` if it supports scenarios).
- [ ] Output is the standard tidy `Forecast` (variable, horizon, point, interval, vintage,
      run_ts) — so the store, scenarios, and reporting layer can consume it generically.
- [ ] Registered in the model registry.
- [ ] Determinism: seeds are accepted and stored.

## Reproduction test
- [ ] A test runs `reproduce()` against cached fixtures or simulated data — **no network**.
- [ ] It asserts the published number / stylized fact within the stated tolerance, or an
      exact internal identity (e.g. decomposition adds up) when real-data comparison must run
      separately with network/keys.
- [ ] In-sample fit sanity is checked (e.g. fitted ≈ observed within a few bp).

## Outputs & interpretation
- [ ] The model exposes its **decomposition**, not just a fitted level.
- [ ] The paper note's plain-English filing explains how to read each output.

## Hygiene
- [ ] `ruff`, `mypy`, `pytest` pass.
- [ ] Module docstring names the paper it reproduces and the reproduction target.
