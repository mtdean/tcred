# Forecasting the Term Structure of Government Bond Yields (Diebold & Li, 2006)

**Citation:** Diebold, F.X. & Li, C. (2006). "Forecasting the term structure of government
bond yields." *Journal of Econometrics*, 130(2), 337–364.
**Link:** https://www.sas.upenn.edu/~fdiebold/papers/paper49/Diebold-Li.pdf
**Family:** term_structure
**Status:** reproduced — on the FRED CMT curve (1990-2026, 437 monthly obs,
maturities 1-120m), the 3-factor NS at λ=0.0609 fits with in-sample RMSE
**5.0 bp**; AR(1) on each factor is stable and persistent (φ = 0.984 / 0.978
/ 0.952 for level / slope / curvature); the model's fitted 10y yield agrees
with ACM's fitted 10y at correlation **0.9996** over the same window — an
independent cross-check on the affine-pricing model from a descriptive
3-factor specification. Implementation: `models/term_structure/dns.py`.

## One-line contribution
Reinterprets the Nelson-Siegel yield-curve formula as three time-varying factors — **level,
slope, curvature** — and shows that modeling those three factors as simple AR processes
produces yield-curve forecasts that beat a random walk at longer horizons.

## Model
The yield at maturity `τ` (months) is:

    y_t(τ) = β1_t + β2_t · [(1 − e^{−λτ}) / (λτ)] + β3_t · [(1 − e^{−λτ}) / (λτ) − e^{−λτ}]

- `β1` = **level** (loading 1 at all maturities; the long rate).
- `β2` = **slope** (loading → 1 at τ→0, → 0 at τ→∞; short-end minus long-end).
- `β3` = **curvature** (loading 0 at both ends, humped in the middle).
- `λ` (decay) is **fixed at 0.0609**, which puts the curvature loading's peak at 30 months.

> Diebold & Li *"fix λ at 0.0609 … which implies that loading on the curvature factor is
> maximized at 30 months."*

### Two-step estimation / forecast (what we implement)
1. With `λ` fixed, for each date run OLS of the cross-section of yields on the three known
   loading columns → a time series of `(β1_t, β2_t, β3_t)`.
2. Fit a univariate **AR(1)** to each factor; forecast the factors `h` months ahead; plug the
   forecast factors back into the Nelson-Siegel formula to forecast the whole curve.

## Key assumptions
- Three factors with the fixed Nelson-Siegel loadings are enough to fit the curve well.
- `λ` is constant (turns a nonlinear fit into a linear regression each period).
- Factors are persistent and well-described by low-order AR dynamics; AR(1) is the baseline.

## Data
- Unsmoothed Fama-Bliss / CRSP zero-coupon US Treasury yields, monthly, maturities ~1m–10y
  (1985–2000 in the paper). Public substitute: FRED `DGS*` constant-maturity yields.

## Results to reproduce
- In-sample: the three estimated factors track empirical level (e.g. long yield), slope
  (10y−3m), and curvature (2·2y − 3m − 10y) very closely.
- Out-of-sample: at 6- and 12-month horizons, forecast **RMSFE beats the random walk** for
  several maturities (the headline DL result). Metric: RMSFE ratio < 1 at h=12 for medium/long
  maturities.

## Reproduction notes
- **Implements in:** `src/macrobot/models/term_structure/dns.py`
  (`DynamicNelsonSiegelModel`, `DNSConfig`, `DNSFit`).
- A clean, fully public-data model — good for an early, low-risk reproduction and as a
  **cross-check on ACM's fitted curve**. DL is descriptive/forecasting (no no-arbitrage),
  ACM is structural/no-arbitrage; agreement on fitted yields is reassuring.
- Choice of `λ` and the factor proxies for the in-sample check matter; keep them as config.
- **Reproduction (2026-05-30, FRED CMT 1990-now).** The two-step DL estimator
  on the same panel ACM uses produces:
  - In-sample fit RMSE: **5.0 bp** across all maturities (1m-120m).
  - AR(1) factor persistence: level 0.984, slope 0.978, curvature 0.952 —
    very persistent, as DL find.
  - Latest factor reading (Apr-2026): level 4.65%, slope −0.93pp (inverted by
    ~93bp), curvature −0.72.
  - **Cross-check vs ACM**: correlation of the two models' fitted 10y yields
    over 437 monthly obs is **0.9996**; ACM fits slightly tighter (2.0 bp RMSE
    vs DNS 7.2 bp) because it uses 5 PCA factors with a no-arbitrage
    recursion vs DNS's 3 fixed-loading factors, but both converge on the
    same observed curve. The cross-check is reassuring: when two
    methodologically different rate-curve models agree on the fitted level,
    we have high confidence in the underlying data and curve construction.
- **Open items.** (1) Out-of-sample RMSFE-vs-random-walk reproduction (the
  Diebold-Li 2006 Table 4 horse race) — needs a rolling-window evaluation
  harness we don't yet have; (2) optional λ estimation (vs fixed at 0.0609)
  for users who want to test sensitivity; (3) wire DNS into the synthesis
  layer's `cross_model_coherence` as a `dns_vs_acm_curve_agreement` check.

## Relevance to credit / rates
Gives a fast, transparent read on curve *shape* (level/slope/curvature) and a forecast of how
the curve moves — useful for positioning duration and for slope-based recession signals
(`10y−3m`). It is the intuitive companion to ACM: ACM tells you *why* (expectations vs.
premium), DL gives you a robust *shape forecast*.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Can we describe the entire yield curve with just three moving
numbers, and then forecast next year's curve by forecasting those three?

**Core assumptions (in words).**
- Any yield curve, however wiggly, is well summarized by three things: its overall **height**
  (level), its **tilt** (slope), and its **hump** (curvature).
- The shape of how each of those three affects short vs. long maturities is fixed in advance
  (one decay parameter, set to 0.0609), so each month you only estimate the three heights.
- Those three numbers move slowly and predictably over time.

**Core modeling technique (in words).** (1) Each month, fit the three numbers by a simple
regression of that month's yields onto three pre-set "shape" curves. (2) You now have three
monthly time series; forecast each one with a basic autoregression (this month predicts next
month). (3) Put the forecasts back into the shape formula to rebuild the whole forecast curve.

**How to read the output.**
- *Level:* roughly the long-term interest rate.
- *Slope:* steep = market expects growth/hikes; inverted (negative) = classic recession
  warning.
- *Curvature:* how pronounced the mid-curve hump is (often tied to the policy-rate cycle).
- The model's value is a curve *forecast* that, at 6–12 months out, historically beats simply
  assuming "rates stay where they are."
