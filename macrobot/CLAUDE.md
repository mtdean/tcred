# CLAUDE.md — Macro Research Bot

> Project instructions for Claude. Read this first in every session. This file is the
> contract for *how* we work; the detailed specs live in `docs/` and are linked below.
>
> **➡️ For current state and what to do next, read `docs/STATUS.md` second.** It tracks
> what's built/verified, how to run things, and the prioritized next steps. The
> iteration-by-iteration log lives in `docs/HISTORY.md`.

## 1. Mission

Build a quantitative-macro research bot that:

1. **Knows the field.** Maintains a living knowledge base (`knowledge/`) of the most
   impactful quantitative-macro research — baseline models, key assumptions, data
   sources, and identification strategies.
2. **Reproduces the models.** Re-implements the core models in a single, heavily
   factored Python package (`src/macrobot/`) so results can be repeated, assumptions
   can be perturbed, and components are reused across model families.
3. **Forms a view.** Runs the models on current public data, stores their forecasts,
   and synthesizes them into points of view on **credit, employment, and interest-rate
   regimes**.
4. **Stress-tests.** Builds and runs scenario/stress paths through the same models.
5. **Feeds TCRED.** Exposes a clean, stable interface so forecasts and scenarios can be
   surfaced as a dashboard inside TCRED (`~/situation-monitor`).

The end user is a buy-side / private-credit data scientist. Bias every modeling and
prioritization decision toward what is decision-relevant for **credit risk and rates**.

## 2. Priority model families

Build in this order (see `docs/ROADMAP.md` for the full plan):

1. **Term structure / rates** — affine no-arbitrage models (ACM-style 3-step linear
   regression, dynamic Nelson-Siegel). Fastest path to a useful, testable artifact and
   the most directly credit-relevant. Decompose yields into expectations + term premium.
2. **Credit & spreads** — excess bond premium (Gilchrist-Zakrajšek), spread
   decomposition, macro→credit linkages, credit-cycle / recession-risk indicators.
3. **DSGE / structural** — Smets-Wouters-class New Keynesian model for coherent
   scenario narratives and shock decompositions. Heaviest to estimate; build last.

Nowcasting / dynamic-factor models are treated as a **data feeder** (current-quarter
GDP/inflation) rather than a headline family, but the `models/` base classes must not
preclude them.

## 3. Operating principles

- **Reproducibility is non-negotiable.** Every model must (a) cite the paper it
  reproduces, (b) document the data vintage used, and (c) ship a test that reproduces a
  published number or stylized fact within a stated tolerance. A model that cannot
  reproduce its source is marked `experimental`.
- **Factor relentlessly.** Shared concerns (data access, transforms, estimation,
  forecasting interface, storage, plotting) live in base classes / utilities, never
  copy-pasted per model. New models subclass `MacroModel`; new sources subclass
  `DataSource`. See `docs/ARCHITECTURE.md`.
- **Assumptions are first-class.** Every model exposes its assumptions/priors/params as
  structured config (dataclasses), so they can be perturbed programmatically for
  scenarios and sensitivity analysis. No magic numbers buried in method bodies.
- **Data vintages matter.** Forecasts are stamped with the data vintage and run
  timestamp. Never silently overwrite history — append. Real-time / vintage data is
  preferred where available (ALFRED, FRED-MD).
- **Separate facts from views.** Model *outputs* are facts and are stored verbatim.
  *Synthesis* ("our view") is a separate, clearly-labeled layer that reads from stored
  outputs and never mutates them.
- **Cite with quotes.** When the knowledge base or synthesis makes a claim that rests on
  a paper, include the citation and an exact quote (user preference).

## 4. Workflow phases

| Phase | What happens | Where |
|------|--------------|-------|
| **Crawl** | Find & summarize impactful papers; extract models, assumptions, data, results to reproduce. | `knowledge/` — run `/crawl-knowledge`, `/add-paper` |
| **Reproduce** | Implement the model in `macrobot`; write a reproduction test. | `src/macrobot/models/` — run `/build-model` |
| **Run & store** | Pull current data, run models, append forecasts. | `forecasts/` store — run `/update-forecasts` |
| **Stress** | Define shock paths, run scenarios through models. | `scenarios/` — run `/stress-scenario` |
| **Synthesize** | Read stored outputs, form a cross-model view on credit/rates/employment. | synthesis layer / reporting |
| **Surface** | Export to the TCRED interface. | `src/macrobot/reporting/tcred.py` |

## 5. Data backbone

Primary public sources (see `docs/DATA_SOURCES.md` for series IDs and access):

- **FRED / ALFRED** (API key available) — primary hub; real-time vintages via ALFRED.
- **U.S. Treasury** — par/zero yield curves, daily.
- **BLS** — employment, CPI, wages.
- **BEA** — GDP and national accounts.
- **FRED-MD / FRED-QD** (McCracken-Ng) — standardized large macro panels for factor models.

The FRED API key is read from the `FRED_API_KEY` environment variable. **Never hardcode
keys or commit them.** Raw pulls are cached under `data/cache/` (git-ignored).

## 6. Coding conventions

- Python ≥ 3.11, **object-oriented**, type-hinted, `dataclasses` for config.
- Package is `macrobot`, importable as `from macrobot...`. Source under `src/` layout.
- Dependencies and tooling pinned in `pyproject.toml`. Format with `ruff`, type-check
  with `mypy`, test with `pytest`.
- Docstrings on every public class/method; each model module's docstring names the
  paper it reproduces and the reproduction target.
- Determinism: seed everything; estimation routines accept and store a seed.
- No network calls in tests — use cached fixtures.

## 7. TCRED integration boundary

TCRED (`~/situation-monitor`) is a **downstream consumer**, not a dependency. `macrobot`
must never import from TCRED. All hand-off goes through `reporting/tcred.py`, which emits
a documented, versioned artifact (a tidy table / JSON of {model, variable, horizon,
point, interval, vintage, run_ts}). Treat that schema as a stable API; version it if it
changes. (TCRED internals were not available when this was written — confirm the exact
schema with the user before wiring it up.)

The hand-off contracts (TCRED bundle and the corp-credit scenario file) live in the
stdlib-only `handoffs` package at `../situation-monitor/handoffs` (since 2026-12-20). It is
installed editable into `venv/` (`venv/bin/pip install -e ../situation-monitor/handoffs`).
`export_tcred_bundle` and `scenario_export.export` run their output through it and raise
`handoffs.ContractError` before writing anything if TCRED or corp-credit would refuse the
file. Additive keys are free; removing or retyping a checked key means bumping the schema
there together with this export. `python -m handoffs` shows every hand-off's status.

## 8. Pointers

- **Current state & next steps → `docs/STATUS.md`** (read at session start)
- Roadmap & phasing → `docs/ROADMAP.md`
- Package architecture & base classes → `docs/ARCHITECTURE.md`
- Data sources, series IDs, access → `docs/DATA_SOURCES.md`
- Knowledge base conventions & paper template → `knowledge/README.md`
- Reusable workflows → `.claude/commands/`
- International credit cycles (corporate + household, by country) → start with
  `docs/INTERNATIONAL_ARCHITECTURE.md` (how it fits, what runs when, how to debug), then
  `docs/INTERNATIONAL_SOURCES.md` (every source: endpoint, series, cache, gotchas) and
  `docs/INTERNATIONAL.md` (plan, log, findings). Health check: `scripts/check_intl_sources.py`.
- Text pipeline (Beige Book, FOMC, speeches, earnings releases) and the work-machine handoff →
  `docs/TEXT_PIPELINE.md` (setup checklist, `scripts/text_pipeline_check.py`, cache bundle)
- Sibling repo **corp-credit** (`~/corp-credit`: corporate-credit warehouse + loan-level loss engine) →
  `docs/STATUS.md` §9 and `docs/DATA_SOURCES.md` "corp-credit". Read its files; never import it (same rule as TCRED).
