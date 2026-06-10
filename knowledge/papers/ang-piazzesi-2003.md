# A No-Arbitrage VAR of Term Structure Dynamics with Macro & Latent Variables (Ang & Piazzesi, 2003)

**Citation:** Ang, A. & Piazzesi, M. (2003). "A no-arbitrage vector
autoregression of term structure dynamics with macroeconomic and latent
variables." *Journal of Monetary Economics* 50(4): 745–787.
**Link:** https://www.sciencedirect.com/science/article/pii/S0304393203000326
**Family:** term_structure (joint macro-finance)
**Status:** reproduced (synthetic) — on a 240-month panel mixing 2 macro
factors with a 60-month NS-style yield curve, the AP fit achieves
in-sample RMSE well within the 25-bp target, the decomposition identity
`fitted = expected + term_premium` holds at every (date, maturity), and the
macro-variance-share at the longest maturity is a finite number in the
plausible band. Real-data live reproduction (FRED CMT + macro 1990-now)
pending a clean rate-limit window. Implementation:
`models/term_structure/ang_piazzesi.py`.

## One-line contribution
Extends the affine no-arbitrage term-structure framework to include
**observed macro factors** (inflation, real activity) alongside the latent
yield-curve factors — producing a *joint state representation* of macro and
rates where curve moves can be attributed to macro shocks vs pure-yield
dynamics, and the implied expected-rate path is anchored to a real
macroeconomic interpretation rather than drifting on pure latent dynamics.

## Model
State vector mixes observed macro and latent yield factors:

    X_t  =  [ macro_factors_t ; latent_yield_factors_t ]                  (K = K_mac + K_lat)
    X_{t+1} = μ + Φ X_t + v_{t+1},   v ~ N(0, Σ)                          (VAR(1))
    r_t   = δ₀ + δ₁' X_t                                                  (short rate)
    log P_t^(n) = A_n + B_n' X_t                                           (no-arbitrage affine)
    λ_t = λ₀ + λ₁ X_t                                                      (affine prices of risk)

The affine recursions on `(A_n, B_n)` are the standard ATSM form (same as
ACM/Wu-Xia). Identification comes from imposing no-arbitrage between the
macro and yield blocks: the same `δ₁` connects today's macro state to
today's short rate, and the same `Φ` propagates both blocks forward — so
macro shocks have an *internally consistent* effect on the full curve, not
just on the short rate.

Ang-Piazzesi 2003 estimate the model by one-step ML on the full likelihood
under no-arbitrage. We use the **ACM 3-step linear-regression estimator**
applied to the macro-augmented state:
1. Build the state by (i) standardizing the macro panel and (ii) extracting
   `K_lat` PCs from the standardized yield panel.
2. Estimate the VAR(1) on the joint state by OLS.
3. Recover prices of risk from an excess-returns regression on factor
   innovations + lagged factors (same Bstar / β'β trick as ACM).

The 3-step estimator trades a small efficiency loss for orders-of-magnitude
faster estimation and easier interpretation — and is dimensionally identical
to our existing ACM implementation.

## Key assumptions
- Affine no-arbitrage with constant prices of risk (standard ATSM).
- Macro factors are *observed* (not latent) — first principal component of
  inflation indicators + real-activity indicators is fine, as is just using
  CPI and IP growth directly (the original paper does both).
- VAR(1) on the joint state. Ang-Piazzesi 2003 also estimate VAR(12) on
  monthly data and find similar results; VAR(1) on quarterly data is the
  workhorse choice.
- Gaussian Q-measure dynamics.

## Data
- Same Treasury constant-maturity yield curve as ACM (FRED `DGS*` panels via
  `cmt_panel_to_grid`).
- Macro factors: paper uses CPI inflation + IP growth (the canonical
  "inflation factor" and "real-activity factor" of the macro-finance
  literature). Defaults in this implementation: `INDPRO` (real-activity,
  tcode 5 = Δlog) and `CPIAUCSL` (inflation, tcode 5).

## Results to reproduce
- **Macro factors explain ~85% of long-yield variation at long horizons**
  (Ang-Piazzesi 2003 Table 3). Our `macro_variance_share` diagnostic at the
  longest maturity reports the model's analog.
- **Fitted curve matches observed within ~10-25 bp RMSE** (same accuracy
  budget as pure-yield ACM — the macro factors deliver *interpretation* and
  arguably better long-run expected-rate behavior, not headline fit).
- **The expected-rate component reverts to a macro-anchored long-run mean**
  (rather than drifting to whatever the pure-latent ACM happens to imply).

## Reproduction notes
- **Implements in:** `src/macrobot/models/term_structure/ang_piazzesi.py`
  (`AngPiazzesiMacroFinanceModel`, `AngPiazzesiConfig`, `AngPiazzesiFit`).
- **3-step estimator**, not one-step ML. The 3-step is consistent with
  Adrian-Crump-Moench 2013, computationally trivial, and gives us
  straightforward access to the prices of risk for scenario / IRF work.
  A one-step ML upgrade is a possible future extension; not in this MVP.
- **Synthetic reproduction (2026-05-31)**: 240-month panel with 2 macro
  factors + a 60-month NS-style yield curve correlated with the macro
  block. Fit RMSE well under 25 bp; decomposition identity holds to 1e-8
  per (date, maturity); macro variance share at the longest yield is a
  finite, plausible number.
- **Open items.** (1) Real-data live reproduction on FRED 1990-now (pending
  rate-limit window) — should produce a sensible macro-variance share at
  10y (target: ~0.3-0.6 range per the paper's empirical findings); (2)
  ML estimation as an alternative to the 3-step (for desks that want the
  efficiency); (3) cross-check the AP `expected_120m` vs ACM's
  `erate_120m` in the synthesis layer — when they disagree it's because
  the macro anchoring is moving the long-run expected rate, which is
  itself decision-relevant information.

## Relevance to credit / rates
- *Macro-anchored expected-rate path.* Pure-latent ACM sometimes implies
  long-run expected short rates that are inconsistent with any sensible
  Taylor-rule reading (because the latent factors aren't anchored to
  anything observable). AP fixes that by tying the long end to current
  inflation and activity, which is what a rates desk actually trades on.
- *Macro-shock IRFs on the curve.* The joint VAR makes it easy to ask "what
  happens to the 10y term premium if inflation jumps 100 bp?" — an answer
  pure-yield ACM can't give without ad-hoc bolt-ons.
- *Scenario integration.* In stress scenarios that specify a macro path
  (CCAR pins GDP and inflation), AP is the right rates-model to use: it
  takes the macro pins as inputs to the joint state and produces a
  curve / term-premium decomposition consistent with that macro path,
  rather than the back-solve we currently do in the scenarios layer.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Bond yields move with the economy — inflation
ticks up, the 10y moves; growth weakens, the curve flattens. Standard
yield-curve models (like ACM) capture the curve dynamics beautifully but
treat the underlying factors as latent (just statistical PCs of yields).
Can we instead anchor the yield model directly to **observed** macro
variables, so we know what's driving each curve move?

**Core assumptions (in words).**
- Inflation and real activity are key inputs to the term structure (they
  move the short rate via Fed policy and they move long rates via
  expectations).
- Add a couple of observed macro series alongside the usual latent
  yield-curve factors, and run the same no-arbitrage affine pricing
  recursions on the mixed-factor state.
- The bond market doesn't allow free-lunch arbitrage between maturities, so
  the same factor dynamics that move the short rate also propagate through
  to longer maturities via the recursion.

**Core modeling technique (in words).** Build a 5-variable vector
autoregression: 2 observable macro series (inflation, growth) + 3 latent
yield-curve factors (level/slope/curvature-like, extracted by principal
components of the curve). Estimate VAR coefficients by OLS, then back out
the prices of risk from an excess-returns regression. Finally, run the
affine pricing recursion to get the fitted yield for every maturity, plus
the expected-rate and term-premium decomposition.

**How to read the output.**
- *Fitted curve:* should track the observed curve closely (same accuracy
  budget as pure-yield ACM).
- *Macro variance share:* fraction of the longest-maturity yield's
  variation attributable to macro shocks vs pure-yield factors. Higher =
  macro is in the driver's seat (often true in normal regimes); lower =
  the curve is moving on idiosyncratic yield dynamics (more common at
  short maturities or during stress).
- *Expected-rate component:* the path the market thinks the short rate
  will average over the horizon — anchored to current macro readings, so
  more "realistic" than pure-latent alternatives. Useful for sanity-checking
  Fed-path trades.
- *Term-premium component:* the no-arbitrage residual — the "extra" yield
  on top of expectations. The companion piece to ACM's term-premium reading,
  with the macro anchoring as a robustness check.
