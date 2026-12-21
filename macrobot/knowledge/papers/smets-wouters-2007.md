# Shocks and Frictions in US Business Cycles (Smets & Wouters, 2007)

**Citation:** Smets, F. & Wouters, R. (2007). "Shocks and Frictions in US Business Cycles:
A Bayesian DSGE Approach." *American Economic Review*, 97(3), 586–606.
**Link:** https://www.aeaweb.org/articles?id=10.1257/aer.97.3.586
**Family:** dsge
**Status:** reproduced — canonical specification matches Pfeifer's `Smets_Wouters_2007.mod`
Dynare replication; one-σ IRFs at the SW2007 posterior means qualitatively and
quantitatively match Figures 3–6 within the expected calibration drift. Full posterior
reproduction (recovering Table 1A/1B via long MCMC on 1966–2004 data) is implemented in
`scripts/estimate_sw.py` but has not yet been run to convergence.

## One-line contribution
The canonical estimated medium-scale New Keynesian DSGE: a fully micro-founded model with
enough nominal and real frictions to fit US macro data as well as a Bayesian VAR, and to
decompose the business cycle into seven structural shocks.

## Model
A New Keynesian model with: sticky prices and wages (Calvo) with partial indexation, external
habit in consumption, investment adjustment costs, variable capital utilization, and fixed
costs in production. Households, a continuum of firms, and a Taylor-rule central bank. The
log-linearized system (the object we implement) comprises a flexible-price block (defining
the natural/flex levels and the output gap) and a sticky-price block, closed by a Taylor rule.

> *"sticky nominal price and wage setting that allow for backward inflation indexation, habit
> formation in consumption and investment adjustment costs that create hump-shaped responses
> of aggregate demand, and variable capital utilisation and fixed costs in production. The
> stochastic dynamics is driven by seven orthogonal structural shocks."*

Seven shocks: total factor productivity, risk premium, exogenous spending, investment-
specific technology, monetary policy, price markup (ARMA), wage markup (ARMA).

Solution: the linearized model is written in canonical form
`A·E_t y_{t+1} + B·y_t + C·y_{t-1} + D·ε_t = 0` and solved for `y_t = P y_{t-1} + Q ε_t`.
`macrobot.solvers.solve_linear_re` auto-selects gensys (Sims 2002, `scipy.linalg.ordqz`)
when scipy is available and falls back to a numpy matrix-quadratic iterator otherwise; both
agree on `P`/`Q` within ~1e-11 (`tests/test_solvers.py`). The likelihood follows from the
Kalman filter on the 7 measurement equations (`macrobot.estimation.kalman_loglik`).

## Key assumptions
- Calvo price/wage setting with indexation of non-optimizers to past inflation.
- External habit; investment adjustment costs in the change of investment; Kimball aggregators
  (curvature parameters) for goods and labor.
- Monetary policy follows an inertial Taylor rule responding to inflation, the output gap, and
  output-gap growth.
- Markup shocks are ARMA(1,1); the rest are AR(1); exogenous spending also loads on the
  productivity innovation.

## Data
Seven quarterly US observables, 1966:1–2004:4: real GDP, consumption, **fixed**
investment, real wage (growth rates, per capita), hours, GDP-deflator inflation, and
the federal funds rate. The investment series is **real fixed private investment**
(`FPI / GDPDEF` in FRED), not the broader `GPDIC1` (real gross domestic investment),
which includes inventory swings and is roughly 2× as volatile (sample std 4.0 vs 2.1
on the 1966–2004 window). Using `GPDIC1` inflates the investment-specific (`sig_eqs`)
and risk-premium (`sig_eb`) posterior shock SDs because the model has to absorb the
extra inventory-driven movement that SW2007 deliberately excludes.

## Results to reproduce
- Posterior means/modes of the ~36 deep parameters (Table 1A/1B) and the structural-shock
  IRFs (e.g., the hump-shaped output response to a monetary tightening).
- Reproduction here verifies the *machinery*: the model is **determinate** at the posterior
  means and its IRFs have the canonical signs (monetary tightening → rate↑, output↓,
  inflation↓, consumption↓, investment↓; output response is hump-shaped, troughing ~4
  quarters out). Full posterior reproduction runs on the user's machine.

## Reproduction notes
- Implemented in `models/dsge/smets_wouters.py`: `SmetsWoutersParams` (posterior-mean
  calibration), `SW_PRIORS` (the prior table), `build_canonical` (the linearized system),
  `measurement` (the 7 observation equations, state augmented to [y_t, y_{t-1}] for growth
  rates), `solve`/`irf`/`loglik`/`reproduce`.
- Estimation: random-walk Metropolis (`macrobot.estimation.rwmh`) over `SW_PRIORS` using the
  Kalman likelihood; driver in `scripts/estimate_sw.py`. Default sample is the SW2007
  estimation window 1966:Q1–2004:Q4 (155 quarters after differencing). Observables follow
  the SW2007 data appendix: GDP/consumption/investment as per-capita log growth, real wage
  as `Δlog(COMPNFB / GDPDEF)`, GDP-deflator inflation, FFR/4, and demeaned per-capita log
  hours.
- **Spec correction (2026-05-29):** the `b` (risk-premium) shock had been coded with a
  spurious coefficient of `-1.0` in both consumption Eulers (E7 flex and E18 sticky). The
  canonical Pfeifer/SW2007 specification has it enter as an additive wedge inside the
  real-rate term `(r + b)`, giving coefficient `+d7` (the same as on `r`) in canonical
  LHS form. Pre-fix: a positive `b` shock spuriously expanded consumption and the loglik
  at the calibrated posterior means was −654K. Post-fix: positive `b` contracts
  consumption through the Euler and raises investment through Tobin's Q (the canonical
  SW dual-channel behavior); loglik at the SW means is −13.9K on the 1966–2004 sample
  (still far from a fitted optimum because parameters are calibrated, not estimated, and
  the data vintage drifts from SW's 2007 vintage). The dual-channel `b`-shock behavior is
  now an asserted test (`tests/test_dsge.py::test_sw_risk_premium_shock_has_dual_channel_dynamics`).
- **Spec correction reversed (2026-12-18).** The 2026-05-29 change above was wrong. In
  SW2007's own code (and Pfeifer's replication) the consumption Euler reads
  `cf = ... − d7·(rrf + 0*b) + b`: `b` is the paper's risk-premium wedge rescaled to
  consumption units, entering the Euler with coefficient 1 and the value-of-capital
  equation with `1/d7`, and the posterior σ_b = 0.24 is in those units. The 05-29 edit
  moved only the Euler rows to rate units (`+d7·b`) while E6/E17 kept `rp = 1/d7`, so a
  positive `b` cut consumption but raised investment. With the Euler coefficient back at
  −1 in canonical LHS form (consumption *and* investment rise together, as SW intend):
  loglik at the posterior means on 1966–2004 FRED data is **−947** (was −10,086; SW2007's
  log marginal data density is about −923), and the smoothed shocks' SDs are 0.94–1.37 of
  their calibrated σ (σ_b had been 10.6×, σ_qs 3.6×). The 05-29 posterior run below
  (σ_b 1.07 vs 0.24, habit 0.49 vs 0.71) was estimated under the misscaled `b`, which
  explains those gaps; it should be rerun. Test:
  `tests/test_dsge.py::test_sw_risk_premium_shock_moves_consumption_and_investment_together`.
- **Historical shock decomposition (2026-12-18).** `historical_decomposition()` uses the
  Durbin-Koopman disturbance smoother (`estimation.disturbance_smoother`); components add
  up to the observables exactly. Matches SW2007's narrative: 2008Q4 GDP collapse from
  risk-premium, investment and spending shocks; 1974 inflation from price and wage
  markups; 1980–81 rates from monetary shocks; wage markups carry 61% of 1966–2004
  inflation contribution variance.
- **IRF verification.** At the calibrated SW posterior means, the one-σ monetary shock
  (σ_em = 0.24) produces r peak ≈ +0.18 (SW2007 Fig 4: ≈+0.15), y trough ≈ −0.32 at q3
  (Fig 4: ≈−0.30 at q4–5), π trough ≈ −0.05 (Fig 4: ≈−0.075), inve trough ≈ −0.51 at q3
  (Fig 4: ≈−0.5). Productivity, spending, investment-specific, and markup shocks all
  produce the canonical signs and rough magnitudes. Magnitude bounds are pinned by
  `test_sw_monetary_shock_peak_magnitudes_match_swfig4`.
- **Posterior reproduction (2026-05-29).** Tuned 2-stage adaptive RWMH (pilot
  → empirical covariance with Roberts-Rosenthal 2.38²/d scaling → 10K main iters,
  10.2% accept) on the 1966:Q2–2004:Q4 sample with all 36 SW2007 parameters estimated
  (including the 5 trend/SS constants). Headline:
  - **31/36 parameters within ±0.2 of the SW2007 Table 1A/1B posterior means**, mean
    |diff| = 0.157 across the full parameter vector.
  - Taylor rule, shock persistences, Calvo wage/price, and most steady-state constants
    match within ±0.1 (`crpi` 1.96 vs 2.04, `crr` 0.72 vs 0.81, `cprobp` 0.64 vs 0.66,
    `cprobw` 0.62 vs 0.70, `constepinf` 0.80 vs 0.78, `ctrend` 0.38 vs 0.43).
  - The structural-shock SDs largely match (`sig_ea` 0.50 vs 0.45, `sig_eg` 0.56 vs
    0.52, `sig_em` 0.33 vs 0.24, `sig_epinf` 0.13 vs 0.14, `sig_ew` 0.28 vs 0.24).
  - Remaining gaps cluster in the **investment block**: `csadjcost` 6.88 vs 5.74,
    `chabb` 0.49 vs 0.71, `csigl` 2.39 vs 1.83, `sig_eb` 1.07 vs 0.24, `sig_eqs` 0.78
    vs 0.45, `crhoqs` 0.51 vs 0.71. Several of these co-move (lower habit ↔ more
    risk-premium variance to explain consumption smoothing), suggesting a posterior
    mode the chain has found but with incomplete mixing across the investment-related
    parameters; further iterations and/or RAM-style adaptive proposal should close the
    gap. The single non-investment outlier is `constelab` (1.42 vs 0.53), set by the
    sample's mean of demeaned log hours — depends on data normalization, not a spec
    issue.
- **Data correction (2026-05-29).** The investment observable was switched from
  `GPDIC1` (real **gross** domestic investment, includes inventory swings, sample
  std 4.0) to `FPI / GDPDEF` (real **fixed** private investment, std 2.1) per SW2007
  §II.B. Pre-fix posterior had `sig_eb` ≈ 2.3 and `sig_eqs` ≈ 1.4; post-fix dropped
  to 1.07 and 0.78 — half the chain's prior shock-SD inflation came from `GPDIC1`'s
  extra inventory volatility that the model was forced to absorb via `b` and `qs`
  shocks.
- **Open items.** (1) Longer / better-mixed chain (50K+ iters, possibly with RAM
  adaptation) to close the residual investment-block gap; (2) confirm posterior
  intervals (not just means) overlap SW2007's once the chain is well-mixed.

## Relevance to credit / rates
SW is the engine for **coherent scenario narratives**: because it is structural, a stress
path can be expressed as a combination of named shocks (a monetary tightening, a risk-premium
spike, a markup shock) and propagated to output, inflation, and rates with internal
consistency. Its shock decompositions explain *why* the rates/credit environment is what it is
— complementing ACM (term premium) and GZ (excess bond premium), which describe *what* prices
are doing.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Can one micro-founded model of households, firms, and a central
bank fit the US economy well enough to (a) tell us which "shocks" drove past booms and busts
and (b) simulate coherent what-if scenarios?

**Core assumptions (in words).**
- Prices and wages are sticky — only some are reset each quarter, and the rest drift with past
  inflation — so monetary policy has real effects.
- People dislike sharp changes (habits in spending, costs to changing investment), which makes
  the economy respond gradually and in hump shapes rather than jumping.
- The central bank follows a smoothed rule: raise rates when inflation or the output gap is
  high, and move only partway each quarter.
- Seven independent "shocks" (technology, demand, investment, monetary, spending, and two
  markup shocks) drive everything.

**Core modeling technique (in words).** Write the economy's equilibrium conditions, take a
log-linear approximation around the steady state, and solve the resulting forward-looking
system for a simple recursive law of motion ("today depends on yesterday plus this quarter's
shocks"). Match it to seven data series with the Kalman filter to get a likelihood, then use
Bayesian methods (priors + MCMC) to estimate the parameters.

**How to read the output.**
- *Impulse responses:* the dynamic path of output, inflation, rates, etc. after a given shock
  — e.g., a surprise rate hike lowers output (hump-shaped, worst ~1 year later) and inflation.
- *Shock/variance decomposition:* how much each of the seven shocks contributes to the ups and
  downs of each variable — i.e., "was this slowdown demand-driven or supply-driven?"
- *Scenarios:* express a stress as a mix of shocks and read off the internally-consistent path
  for growth, inflation, and rates — the structural complement to the term-premium and
  excess-bond-premium signals.
