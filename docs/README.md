# macrobot docs

This directory is the canonical reference for macrobot. Three flavors of material:

- **Notebooks** (`docs/notebooks/`) — runnable Jupyter walkthroughs of each model
  family. Each notebook fits the model on a cached fixture, exercises the inputs
  and outputs, and shows the use case in context. They double as a smoke test for
  the public API and as documentation; if a notebook stops running, the code has
  drifted from its narrative.
- **Architecture** (`docs/architecture/`) — focused per-area design docs. Read
  `OVERVIEW.md` first; the rest dive into individual subsystems.
- **API** (`docs/api/`) — the wire and Python contracts: the HTTP service routes
  and schemas (`SERVICE.md`), the importable Python surface (`PYTHON_API.md`),
  and the TCRED export schema with its versioning rules (`TCRED_CONTRACT.md`).

The top-level `CLAUDE.md` (project contract) and `docs/STATUS.md` (current state +
next steps) sit one directory up; this folder is *reference* and changes more
slowly than `STATUS.md`.

## Layout

```
docs/
├── README.md                this file
├── ARCHITECTURE.md          original high-level design — see architecture/ for newer per-area splits
├── DATA_SOURCES.md          FRED / ALFRED / Treasury / BLS / BEA series IDs
├── ROADMAP.md               phased plan
├── STATUS.md                living state — read at session start
├── architecture/
│   ├── OVERVIEW.md          how the pieces fit
│   ├── BASE_CLASSES.md      MacroModel lifecycle (fit / simulate / invert / reproduce)
│   ├── FORECAST_STORE.md    append-only parquet store; query semantics
│   ├── SCENARIOS.md         Scenario / ObservablePath / ShockSequence + run_scenario
│   ├── SYNTHESIS.md         cross-model coherence + regime view layer
│   └── SERVICE.md           HTTP service: lazy engine, dependency injection, CORS
├── api/
│   ├── SERVICE.md           HTTP routes + JSON schemas
│   ├── PYTHON_API.md        importable Python entry points
│   └── TCRED_CONTRACT.md    versioned export schema for TCRED
└── notebooks/
    ├── 00_quickstart.ipynb
    ├── term_structure/
    │   ├── 01_acm.ipynb     Adrian-Crump-Moench (term premium decomposition)
    │   ├── 02_dns.ipynb     Dynamic Nelson-Siegel
    │   ├── 03_breakeven.ipynb
    │   ├── 04_ang_piazzesi.ipynb
    │   └── 05_shadow_rate.ipynb
    ├── credit/
    │   ├── 01_ebp.ipynb     Gilchrist-Zakrajšek excess bond premium
    │   ├── 02_nfci.ipynb    Brave-Butters NFCI
    │   ├── 03_sahm.ipynb    Sahm rule
    │   ├── 04_yield_curve_probit.ipynb     Estrella-Mishkin
    │   ├── 05_distance_to_default.ipynb    Bharath-Shumway
    │   ├── 06_recession_ensemble.ipynb
    │   ├── 07_credit_spread.ipynb   Collin-Dufresne-Goldstein-Martin (IG/HY OAS fair value + gap)
    │   ├── 08_default_cycle.ipynb   Duffie-Saita-Wang (loss-cycle logit hazard)
    │   ├── 09_volatility.ipynb      Bollerslev GARCH(1,1) (rates MOVE-proxy + spread vol)
    │   └── 10_funding_stress.ipynb  Brunnermeier-Pedersen (money-market stress regime)
    ├── dsge/
    │   ├── 01_smets_wouters.ipynb
    │   └── 02_nk_small.ipynb
    ├── macro/
    │   └── 01_bvar.ipynb    Litterman-Minnesota BVAR
    └── nowcasting/
        └── 01_dfm.ipynb     Stock-Watson dynamic factor model
```

## Conventions

- **Notebooks are runnable end-to-end and offline.** They use the fixtures in
  `tests/conftest.py` (synthetic curves, synthetic panels) rather than FRED, so
  they execute in any environment without an API key. The `.from_fred()` path is
  shown as a code cell for reference but the demo uses a fixture.
- **Every notebook has the same shape**: paper + use case → assumptions →
  inputs → fit → outputs → scenario use → caveats.
- **Knowledge notes (`knowledge/papers/*.md`)** capture paper-level theory; the
  notebooks here capture practitioner-level usage. They cross-link.
- **Don't write code-derivable facts here.** Module paths, function names, and
  signatures live in the code; docs describe *why* and *when*. If you find
  yourself copying a docstring, link to the source instead.
