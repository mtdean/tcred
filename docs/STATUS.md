# STATUS — project state & handoff

> Living handoff doc. Read this **second** (after `CLAUDE.md`) at the start of a session.
> It records what is built, what is verified, how to run it, and what to do next.
> Update it as work progresses.

_Last updated: 2026-05-31. **All flagged second-tier models landed + fully
wired into the synthesis layer.** Fourteen reproduced priority models, with
the synthesis layer now consuming signals from every one of them:
- `cross_model_coherence` runs five pairwise checks (short-rate level,
  curve slope, stress sign, DNS-vs-ACM curve agreement, **AP-vs-ACM
  expected-rate agreement**).
- `regime_view` surfaces the full evidence stack — EBP, real FFR, recession
  probability (ensemble-preferred, EBP-fallback), curve slope, NFCI z-score,
  ensemble component agreement + per-component probabilities, **Wu-Xia
  shadow rate + implicit-easing gap + stance label, AP macro-anchored
  10y expected rate + term premium**.

Today's last increment is the remaining two second-tier builds + their
synthesis wiring:

- **Wu-Xia shadow rate**: thin wrapper around the Atlanta Fed's published
  monthly `WUXIASHADOWRATE` series (we don't rebuild the SRTSM ourselves —
  marginal value vs the published series is small). 5-bucket stance classifier
  (`accommodative_zlb` / `accommodative` / `neutral` / `tight` / `very_tight`),
  shadow-vs-FFR gap quantifying implicit easing during ELB regimes, and the
  right policy-stance input for scenarios that take rates back to the floor
  (e.g. CCAR-SA-2026).
- **Ang-Piazzesi macro-finance ATSM**: extends the ACM 3-step linear-regression
  estimator to a **mixed-factor state** (observed macro factors alongside
  latent yield PCs). Produces a joint state representation of macro and rates
  where the long end is anchored to inflation and real activity rather than
  drifting on pure-latent dynamics. On synthetic data: fit RMSE well under the
  25-bp target, decomposition identity holds to 1e-8 per (date, maturity),
  macro-variance-share at longest maturity is a plausible finite number.

Earlier today: synthesis wiring (DNS-vs-ACM in `cross_model_coherence` +
recession ensemble in `regime_view`) + NFCI as the first second-tier model.

1. **DNS-vs-ACM curve agreement** wired into `synthesis/cross_model_coherence`
   as a 4th check (the live spot-check shows DNS and ACM agree at corr 0.9996
   on fitted 10y; the synthesis layer now reports this as a continuous
   facts-vs-model integrity signal with a 25-bp default tolerance).
2. **Recession-probability ensemble** wired into `synthesis/regime_view`:
   when the `recession_ensemble` model is in the store, `regime_view` uses
   the ensemble probability as its recession-risk source (`recession_risk_source
   = "ensemble"`) and surfaces per-component agreement in `evidence`; falls
   back gracefully to EBP-only when the ensemble isn't available.
3. **NFCI** (Brave-Butters 2011 / Brave-Kelley 2017) added as a second-tier
   model: regime classifier + one-variable recession probit; auto-slots into
   the recession ensemble as a 4th methodologically-independent component
   (NFCI's 105 inputs barely overlap with EBP/YC-probit/Sahm).

**Five new models landed earlier in the session**: TIPS Breakeven Decomposition
(AACM 2016 — inflation companion to ACM), Bayesian VAR with Minnesota prior
(Litterman 1986 — workhorse macro forecaster), Sahm rule (real-economy
recession indicator), Estrella-Mishkin yield-curve recession probit, and the
**recession-probability ensemble** that combines those two new probits with
the existing GZ-EBP probit (now extended to also include NFCI).

The recession-ensemble layer is the headline addition: three methodologically
independent recession signals (real-economy = Sahm on UNRATE, rates = probit on
10y-3m, credit = probit on EBP) averaged into a single probability, with the
cross-component standard deviation surfaced as the *disagreement* signal a desk
actually uses for decision-making.

**Earlier today: three models landed** — nowcasting
(Stock-Watson DFM), single-name credit risk (Bharath-Shumway naive DD), and a
yield-curve cross-check on ACM (Diebold-Li DNS).

The DNS increment: two-step Diebold-Li 2006 with fixed λ=0.0609 — per-date
cross-sectional OLS for level/slope/curvature, then AR(1) on each factor for
forecasting. Live on the FRED CMT curve (1990-now, 437 monthly obs): in-sample
fit RMSE **5.0 bp** across maturities 1-120m; AR(1) persistence φ = 0.984 /
0.978 / 0.952 (level/slope/curvature) matching Diebold-Li; latest factor
reading shows level 4.65%, **slope −0.93pp** (inverted by ~93bp), curvature
−0.72. The headline cross-check: DNS-vs-ACM fitted 10y yield correlate at
**0.9996** over 437 obs — two methodologically very different rate-curve
models (3 fixed-loading NS factors with no no-arbitrage vs 5 PCA factors with
affine-pricing recursion) converge on essentially the same fitted curve, which
is a strong signal of underlying data integrity.

**Two new model families landed earlier in the day**: nowcasting
(Stock-Watson DFM) and single-name credit risk (Bharath-Shumway naive DD).
Phase 4 (stress engine → reporting → cross-model synthesis) remains feature-
complete; the new pieces fill the two biggest remaining gaps for a buy-side
credit/rates desk: real-time current-quarter macro inputs and per-firm default
ranking. (1) `src/macrobot/models/nowcasting/dfm.py` — static-PCA DFM with
VAR(1) factor dynamics + OLS bridge equation. Live run on a 12-series quarterly
FRED panel (1960-now): K=3 factors explain 73% of standardized-panel variance;
bridge R² = 0.88 on GDP-growth Δlog; nowcast on latest quarter matches realized
Δlog within ~15bp; factor loadings cleanly separate real-activity / prices /
monetary regimes. (2) `src/macrobot/models/credit/distance_to_default.py` —
closed-form naive Bharath-Shumway DD on a user-supplied firm panel
`(equity, equity_vol, debt_face, equity_return_lag)`. AUC ≈ 1.0 on a synthetic
stressed-vs-healthy cross-section; ranks names by EDF with portfolio summary
stats. No live data source — single-name fundamentals aren't free; users wire
their own panel. Twelve new tests pass; both paper notes filed under
`knowledge/papers/`._

---

## 1. Where we are

Three priority model families are implemented and pass offline tests. The package layout,
data layer, forecast store, update pipeline, reporting boundary, knowledge base, and a
macro-modeling skill are all in place.

| Area | Status | Key files |
|------|--------|-----------|
| Package scaffold, base classes | done | `src/macrobot/{config,data/base,models/base}.py` |
| Data layer | FRED implemented; Treasury/BLS/BEA/FRED-MD stubs | `src/macrobot/data/*.py` |
| **ACM term structure** (rates) | reproduced — 10y TP corr 0.91 vs NY Fed, RMSE 93bp | `models/term_structure/acm.py` |
| **Excess Bond Premium** (credit) | reproduced — 12m recession probit AUC 0.876 | `models/credit/ebp.py` |
| **Smets-Wouters 2007** (DSGE) | reproduced — canonical spec + IRFs match Figs 3–6 | `models/dsge/smets_wouters.py` |
| **Stock-Watson DFM** (nowcasting) | reproduced — 12-series K=3 explains 73% var, GDP bridge R²=0.88 | `models/nowcasting/dfm.py` |
| **Naive distance-to-default** (credit, single-name) | reproduced — perfect AUC on stressed/healthy synthetic cross-section | `models/credit/distance_to_default.py` |
| **Diebold-Li DNS** (rates, cross-check on ACM) | reproduced — fit RMSE 5.0bp on 1990-now CMT, corr 0.9996 with ACM 10y fit | `models/term_structure/dns.py` |
| **TIPS Breakeven Decomposition** (AACM 2016 — inflation companion to ACM) | reproduced (synthetic MVP) — survey-based decomposition; identity holds to machine precision | `models/term_structure/breakeven.py` |
| **BVAR Minnesota** (Litterman 1986, workhorse macro forecaster) | reproduced — coef recovery <0.30 on synthetic VAR(2), shrinkage detectable on short samples | `models/macro/bvar.py` |
| **Sahm Rule** (real-economy recession signal) | reproduced — fires within recession episodes, AUC > 0.6 on synthetic (~0.9 on real US data) | `models/credit/sahm.py` |
| **Estrella-Mishkin yield-curve probit** (rates-based recession signal) | reproduced — negative slope coefficient, AUC > 0.6 on synthetic (~0.85 on real US data) | `models/credit/yield_curve_probit.py` |
| **Recession-probability ensemble** (Sahm + YC probit + EBP + NFCI) | reproduced — averages component probs, surfaces cross-method disagreement as decision signal | `models/credit/recession_ensemble.py` |
| **NFCI / Chicago Fed financial conditions** | reproduced (synthetic) — regime classifier + 1-var recession probit; 4th ensemble component | `models/credit/nfci.py` |
| **Wu-Xia shadow rate** (effective policy stance at the ELB) | reproduced (synthetic) — 5-bucket stance classifier + shadow-vs-FFR implicit-easing gap | `models/term_structure/shadow_rate.py` |
| **Ang-Piazzesi macro-finance ATSM** (joint macro+yields, ACM 3-step on mixed-factor state) | reproduced (synthetic) — fit RMSE within budget, decomposition identity holds, macro variance share computed | `models/term_structure/ang_piazzesi.py` |
| Small NK reference model | implemented, verified | `models/dsge/nk_small.py` |
| Linear-RE solver: numpy iterator + scipy gensys (QZ); Kalman + probit + RWMH + FEVD | done | `solvers/{linre,gensys}.py`, `estimation.py` |
| Forecast store (parquet↔CSV fallback) | done | `forecasts/store.py` |
| `update_forecasts` pipeline + CLI | done | `forecasts/update.py`, `scripts/update_forecasts.py` |
| TCRED export boundary | schema v0.1.0 (confirm with user) | `reporting/tcred.py` |
| Validation scripts (run on user machine) | written | `scripts/validate_acm_termpremium.py`, `validate_ebp.py`, `estimate_sw.py` |
| Knowledge base: 4 deep notes + consolidated filing | done | `knowledge/papers/*.md`, `knowledge/consolidated-learnings.md` |
| Macro-modeling skill (repo + portable) | done | `skills/macro-modeling-agent/` |

**Tests:** 123 offline tests pass (`tests/`) — 26 baseline + 6 in `test_solvers.py`
+ 2 in `test_dsge.py` + 1 in `test_acm.py` + 10 in `test_scenarios.py`
+ **22 in `test_synthesis.py`** (16 prior + 6 new for AP-vs-ACM coherence
check + Wu-Xia shadow signals + AP macro-anchored decomposition surfacing)
+ 6 in `test_dfm.py` + 6 in `test_distance_to_default.py` + 6 in `test_dns.py`
+ 6 in `test_breakeven.py` + 6 in `test_bvar.py` + 8 in `test_recession_ensemble.py`
+ 6 in `test_nfci.py` + 6 in `test_shadow_rate.py` + 6 in `test_ang_piazzesi.py`.
See §4 for the runner caveat.

---

## 2. Environment notes (important for Claude Code)

This work was started in the Cowork desktop sandbox, which has **no scipy and no network**
(egress proxy blocks PyPI and data hosts). That shaped two choices you are inheriting:

- The DSGE solver has **two implementations**: a numpy matrix-quadratic iterator
  (`solvers/linre.py`, no scipy dependency, used in the original offline sandbox) and a
  scipy gensys / QZ solver (`solvers/gensys.py`, Sims 2002). `macrobot.solvers.solve_linear_re`
  auto-picks gensys when scipy is importable and falls back to the numpy iterator otherwise.
  SW / NK models import the auto-selector, so on this machine they run through gensys.
- All "reproduction vs. real data" runs (FRED, NY Fed ACM series, Fed EBP CSV, SW estimation)
  were deferred to **the user's machine**, where scipy is a pinned dependency and network +
  `FRED_API_KEY` (in `.env`) are available.

On the user's machine (where Claude Code runs) these constraints are gone: scipy is installed
via `pip install -e ".[dev]"`, `pytest`/`ruff`/`mypy` work, and the validation scripts can hit
FRED. **The numpy `.env` holds the FRED key — never commit it (already git-ignored).**

---

## 3. What "verified" means per model

- **ACM** (`acm.py`): the yield decomposition identity (fitted = expectations + term
  premium) is exact; in-sample fit ≈2bp on simulated data. **Real reproduction
  (2026-05-29)**: against the NY Fed ACM 10y term premium on 1990–2026 (436 monthly
  obs), `corr_level = 0.911`, `corr_change = 0.886`, `RMSE = 93bp`, `bias = +73bp` —
  both series in the expected [-1.3%, +5%] range, ours std 1.38% vs NY Fed 1.20%. The
  +73bp residual bias is consistent with the FRED-CMT-vs-GSW-zero-coupon
  methodological gap. (Pre-fix the bias was +780bp — a units bug in the Jensen
  convexity recovery; rescaled to dimensionless log-return units, see paper note.)
- **EBP** (`ebp.py`): recession-risk probit recovers the signal on synthetic data
  (AUC≈0.75, positive EBP coefficient). **Real reproduction (2026-05-29)**: on the
  Fed-published GZ/EBP series + FRED controls (1973–2024, 531 monthly obs), the 12m
  recession probit gives **AUC 0.876** (GZ paper ~0.89), with expected coefficient
  signs (EBP +1.60, slope −0.39, real FFR +0.05). Current fitted 12m recession
  probability ≈ 6.9%.
- **Smets-Wouters** (`smets_wouters.py`): solves **determinate** (spectral radius 0.97);
  gensys cross-check in `tests/test_solvers.py` agrees with the numpy iterator to ~1e-11
  on `P`/`Q`. At the calibrated SW posterior means the one-σ monetary-shock IRFs match
  SW2007 Fig 4 within calibration drift (r peak +0.18 vs paper +0.15; y trough −0.32 @ q3
  vs paper −0.30 @ q4–5; π trough −0.05 vs paper −0.075; inve trough −0.51 vs paper −0.5).
  Risk-premium shock now exhibits the correct **dual channel** (contraction through Euler,
  expansion of investment through Tobin's Q) after a coefficient correction on `b` in E7/E18
  on 2026-05-29 — see the paper note for the pre/post-fix loglik. Observables in
  `scripts/estimate_sw.py` now follow SW2007 §II.B (real wage = `COMPNFB / GDPDEF`,
  default sample 1966:Q1–2004:Q4).

---

## 4. How to run (on the user's machine)

```bash
cd ~/macro-research                 # or wherever the repo lives
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"             # pulls numpy/pandas/scipy/statsmodels/pyarrow + dev tools
export FRED_API_KEY=...             # already in .env; load it however you prefer

pytest                              # full suite (needs pyarrow for the store test)
ruff check . && mypy src            # lint + types

# Reproduction / validation (need network + FRED key):
python scripts/validate_acm_termpremium.py --start 1990-01-01
python scripts/validate_ebp.py --start 1973-01-01
python scripts/estimate_sw.py --quick      # pipeline smoke test; drop --quick for real run

# Live forecasts -> store -> TCRED export:
python scripts/update_forecasts.py
```

Test-runner caveat: the Cowork sandbox lacked `pytest`/`pyarrow`, so tests were executed by
calling the test functions directly. In a normal venv just use `pytest`. The store falls back
to CSV when no parquet engine is present, but with pyarrow installed it uses parquet.

---

## 5. Next steps (prioritized)

1. **TCRED wiring** (Phase 4 → 5 hand-off): confirm the exact export schema
   with the user (`reporting/tcred.py`, currently v0.1.0), then validate the
   hand-off artifact against TCRED ingestion at `~/situation-monitor`. With
   the synthesis layer now producing `regime_view` + `scenario_panel`, the
   hand-off has both *facts* (per-model paths from the store) and *views*
   (regime labels + coherence flags) ready to surface. `macrobot` must never
   import TCRED.
2. **Schedule** `update_forecasts` + `run_scenario` (daily/weekly) so the
   store stays current; then `run_synthesis` can be a cheap downstream
   read-only call from a dashboard.
3. **Optional stress-engine extensions** (not blocking Phase 5): (a) an
   `EBP → SW.b_shock` feedback loop so a spread blowout feeds back into the
   structural path rather than being a downstream consumer only; (b) richer
   scenario library (custom user scenarios specified in YAML / JSON);
   (c) longer/RAM-style MCMC for SW to close the residual investment-block
   gap from the 10K-iter chain.
4. **Historical shock decomposition** for SW (Kalman smoother) — FEVD is done; the smoother is
   the remaining piece for "this slowdown was demand- vs. supply-driven" narratives.
5. **TCRED wiring** — confirm the exact export schema with the user
   (`reporting/tcred.py`, currently v0.1.0), then validate the hand-off
   artifact against TCRED ingestion at `~/situation-monitor`. With all 14
   models, the synthesis layer (`regime_view` + `cross_model_coherence` +
   `scenario_panel`), and the Phase 4 CCAR engine now wired end-to-end, the
   TCRED hand-off has both facts (per-model paths from the store) and views
   (regime labels + coherence flags + ensemble probabilities + shadow stance
   + AP macro-anchored decomposition) ready to surface. `macrobot` must
   never import TCRED.

---

## 6. Repo orientation (quick map)

```
CLAUDE.md                      how we work (read first)
docs/STATUS.md                 this file — current state + next steps (read second)
docs/{ROADMAP,ARCHITECTURE,DATA_SOURCES}.md
.claude/commands/              /crawl-knowledge /add-paper /build-model /update-forecasts /stress-scenario
knowledge/                     reading-list.md, consolidated-learnings.md, papers/*.md
src/macrobot/
  data/        FRED (impl) + Treasury/BLS/BEA/FRED-MD (stubs) + transforms + curves
  models/      term_structure/{acm,dns,breakeven,shadow_rate,ang_piazzesi}.py, credit/{ebp,distance_to_default,sahm,yield_curve_probit,recession_ensemble,nfci}.py, dsge/{smets_wouters,nk_small}.py, nowcasting/dfm.py, macro/bvar.py
  solvers/     linre.py (numpy iterator), gensys.py (scipy QZ); __init__.py auto-selects
  estimation.py  probit, AUC, Kalman loglik, log_prior, rwmh
  forecasts/   store.py, registry.py, update.py
  reporting/   tcred.py, validation.py
  scenarios/   base.py + ccar.py (coordinator) + fed_ccar.py (live ingest) + library.py + report.py
  synthesis/   views.py (scenario_panel, cross_model_coherence, regime_view)
scripts/       validate_*.py, estimate_sw.py, run_scenario.py, run_synthesis.py, update_forecasts.py
tests/         test_{scaffold,acm,validation,ebp,update,dsge,solvers,scenarios,synthesis,dfm,distance_to_default,dns,breakeven,bvar,recession_ensemble,nfci,shadow_rate,ang_piazzesi}.py  (117 tests, +1 fixture)
skills/macro-modeling-agent/   the macro-modeling agent skill (+ portable .skill rebuildable)
```

## 7. Conventions reminder (from CLAUDE.md)
Reproducibility (cite paper + data vintage + a reproduction test), relentless factoring (shared
concerns in base classes/utils), assumptions as frozen-dataclass config (scenarios perturb a
copy), append-only vintage-stamped forecasts, facts separated from views, and citations carry an
exact quote.
