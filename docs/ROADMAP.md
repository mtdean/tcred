# ROADMAP

Phased plan. Each model only graduates when it has a passing reproduction test.

## Phase 0 — Foundations (scaffold)
- [x] Repo layout, `pyproject.toml`, `CLAUDE.md`, docs.
- [x] `DataSource` base + FRED/ALFRED client (cached, vintage-aware) + curve grid helper.
- [x] `MacroModel` base + `ForecastStore` + `ModelRegistry`.
- [~] Treasury / BLS / BEA / FRED-MD loaders (stubs in place; FRED implemented).
- [~] CI-style local checks: `ruff`, `mypy`, `pytest` (configured; tests written).

## Phase 1 — Term structure / rates (first real model)
- [x] **ACM affine term-structure model** (Adrian-Crump-Moench 2013): 3-step linear
      regression, 5 pricing factors (PCs of yields). Output: fitted yields, expected
      short-rate path, term premium. *Implemented in `models/term_structure/acm.py`;
      `from_fred()` wires real data; synthetic test passes (decomposition identity exact,
      in-sample fit ~2bp).*
  - *Reproduction target:* term-premium series tracks the NY Fed published ACM series
    (correlation / RMSE within tolerance). **Pending:** runs on the user's machine
    (needs network + GSW/NY Fed series); internal identity verified here.
- [ ] **Dynamic Nelson-Siegel** (Diebold-Li 2006) as a lighter level/slope/curvature
      alternative and cross-check.
- [ ] Forecasts stored: 3m/2y/10y yields, 10y term premium, expected average short rate.

## Phase 2 — Credit & spreads
- [x] **Excess Bond Premium** (Gilchrist-Zakrajšek 2012) recession-risk probit on public
      data. *Implemented in `models/credit/ebp.py`; `from_fred()` loads the Fed EBP CSV +
      FRED controls + NBER; numpy probit in `estimation.py`; synthetic test passes
      (AUC≈0.75, EBP coef strongly positive). Validation: `scripts/validate_ebp.py`.*
  - *Reproduction target:* EBP rises ahead of NBER recessions; recession-risk probit AUC vs.
    the Fed FEDS-note result. Runs on the user's machine (network + FRED key).
  - *Note:* bond-level EBP construction needs a non-public micro panel; we reproduce the
    decision-relevant predictive result on the published EBP and ship an *experimental*
    simplified-EBP construction (`construct_simplified_ebp`).
- [ ] Macro→credit linkages: map term-structure / EBP / activity factors to spread moves.
- [ ] Credit-cycle regime indicator (combine EBP, slope, real activity).

## Phase 3 — DSGE / structural
- [x] **Smets-Wouters (2007)** medium-scale NK model, 7 shocks. *Implemented in
      `models/dsge/smets_wouters.py`: full linearized system, numpy linear-RE solver
      (`solvers/linre.py`), Kalman likelihood, IRFs, FEVD. Solves determinate with canonical
      IRF signs (verified offline). Small NK reference model `nk_small.py` anchors the
      machinery. Bayesian estimation via `estimation.rwmh`; driver `scripts/estimate_sw.py`.*
  - *Reproduction target:* reported IRFs / posterior means on 1966–2004. Machinery verified
    offline (determinacy + IRF signs); full posterior reproduction runs on the user's machine.
  - *Validation TODO:* check equation coefficients & constructed observables against published
    SW2007 IRFs/posteriors before marking `reproduced`; consider a scipy gensys cross-check.
- [~] Shock decomposition + scenario narratives feeding the stress engine. *(FEVD done;
      historical shock decomposition via a Kalman smoother still TODO.)*

## Phase 4 — Synthesis & stress engine
- [ ] Cross-model view layer: read `ForecastStore`, reconcile GDP / inflation / rates /
      spreads across models, flag disagreement.
- [ ] `StressScenario` engine: named shock paths (rate shock, spread blowout, growth
      stop) run through every compatible model.
- [ ] Standard library of scenarios (e.g. CCAR-style severely-adverse analog).

## Phase 5 — TCRED dashboard
- [ ] Finalize `reporting/tcred.py` export schema with the user.
- [ ] Scheduled refresh (daily/weekly) of `/update-forecasts`.
- [ ] Hand-off artifact validated against TCRED ingestion.

## Cross-cutting backlog
- Nowcasting / dynamic-factor feeder for current-quarter GDP & inflation.
- Vintage/real-time evaluation harness (forecast vs. realized, by vintage).
- ML baselines (gradient-boosted trees, factor-augmented) as challengers, not headline.
