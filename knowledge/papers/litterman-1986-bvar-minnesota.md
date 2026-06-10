# Forecasting with Bayesian Vector Autoregressions — Five Years of Experience (Litterman, 1986)

**Citation:** Litterman, R. B. (1986). "Forecasting with Bayesian Vector Autoregressions —
Five Years of Experience." *Journal of Business & Economic Statistics*, 4(1), 25–38.
**Companion:** Bańbura, M., Giannone, D., & Reichlin, L. (2010). "Large Bayesian vector
autoregressions." *Journal of Applied Econometrics* 25(1): 71–92.
**Link:** https://www.jstor.org/stable/1391384
**Family:** macro (workhorse forecasting)
**Status:** reproduced — on a synthetic VAR(2) DGP (300 quarters, 4 variables, stable
coefficients, diagonal-dominant cross effects), the Minnesota-posterior mean recovers
the true coefficient matrix to within max |error| < 0.30 per element; shrinkage toward
the random-walk prior is detectable on small samples; in-sample R² is strongly
positive. Implementation: `models/macro/bvar.py`.

## One-line contribution
Shows that an unrestricted multivariate VAR over-fits aggressively on macro data,
and that a simple **shrinkage prior** centered on the random walk (own first lag) +
zero (all other coefficients) — the **Minnesota prior** — produces forecasts that
out-perform unrestricted VARs, structural macro models, and naive benchmarks at
business-cycle horizons.

## Model
A VAR(p) on `n` variables:

    y_t = c + A_1 y_{t-1} + A_2 y_{t-2} + … + A_p y_{t-p} + u_t,    u_t ~ N(0, Σ)

The Minnesota prior assumes each coefficient `[A_ℓ]_{ij}` is *a priori* Normal,
centered at a value `δ_{ij}` (= prior_persistence for own first lag, 0 otherwise),
with prior standard deviation

    σ_prior_{ij,ℓ} = (λ / ℓ^γ) · (σ_i / σ_j) ·  {1                  if i = j (own lag)
                                                  μ                 if i ≠ j (cross lag)}

where `(σ_i, σ_j)` are residual standard deviations of univariate AR(p)s on each
variable (the scaling lets the prior treat variables on very different scales
fairly). The hyper-parameters `(λ, μ, γ)` are the only tuning knobs — typical
values from Bańbura-Giannone-Reichlin 2010:
- `λ ≈ 0.1` (overall tightness — smaller = more shrinkage)
- `μ = 0.5` (cross-lag tighter than own-lag by 2×)
- `γ = 1.0` (linear lag decay)

With the conjugate Normal-Inverse-Wishart prior, the posterior is closed-form. The
*dummy-observations* implementation (Karlsson 2013) encodes the prior as artificial
data rows so the posterior mean is just OLS on the augmented sample — what we do.

## Key assumptions
- Linear Gaussian VAR — captures most macro comovement at quarterly frequency.
- The Minnesota prior centers on "random walks are a sensible default for differenced
  macro series"; for stationary series (`UNRATE` post-Δ, `FEDFUNDS` post-Δ, etc.)
  set `prior_persistence` closer to 0.
- Hyper-parameters fixed (not estimated); BGR 2010 show robustness to reasonable
  variation in `(λ, μ, γ)`.

## Data
Any small-to-medium-dimensional macro panel of stationary series. Default panel in
`from_fred`: GDP growth, CPI inflation, ΔUNRATE, ΔFFR, Δ10y, ΔBAA — six variables
covering real activity, prices, monetary, and credit dimensions.

## Results to reproduce
- **Out-of-sample forecast accuracy beats unrestricted VAR** on macro data
  (Litterman 1986 Table 1; BGR 2010 Table 4).
- **Larger BVARs beat smaller ones** with enough shrinkage (BGR 2010's
  headline) — adding more variables helps when the prior controls overfitting.

## Reproduction notes
- **Implements in:** `src/macrobot/models/macro/bvar.py` (`BVARMinnesotaModel`,
  `BVARConfig`, `BVARFit`).
- **Estimator:** dummy-observations implementation of the Minnesota prior — the
  full prior is encoded as artificial data rows so the conjugate posterior mean is
  literally `np.linalg.lstsq` on the augmented (real + dummy) sample. No MCMC.
- **Forecasts:** posterior-mean iterated forecast `h` steps ahead, with ±1.96σ
  bands from the *one-step* residual covariance (a conservative band that doesn't
  inflate with horizon — a tighter band would track the iterated forecast-error
  variance through the VAR's MA representation; that's a planned upgrade).
- **Synthetic reproduction (2026-05-30).** On a stable VAR(2) DGP with 300
  quarters, 4 variables, diagonal-dominant cross effects: max |coef error|
  < 0.30 with `overall_tightness = 0.5`. Shrinkage toward the prior is visible
  on short (T = 40) samples — tight prior pulls own-first-lag toward
  `prior_persistence = 1.0` more than the loose prior does.
- **Open items.** (1) Real-data reproduction vs unrestricted-VAR on FRED panel
  — needs a rolling-window out-of-sample harness; (2) horizon-tracking
  forecast bands from the MA representation; (3) sum-of-coefficients and
  initial-conditions dummy observations (BGR 2010 §2.1 "single-unit-root" and
  "no-cointegration" priors) for additional shrinkage in unit-root series.

## Relevance to credit / rates
This is the **workhorse forecasting tool** the buy-side actually runs alongside
structural models. For a credit/rates desk:
- *Independent forecast cross-check on SW.* When SW and BVAR agree on the GDP
  path, high confidence. When they disagree, that's a model-risk signal worth
  surfacing in the synthesis layer.
- *Density forecasts.* Unlike SW which gives point IRFs from named shocks, BVAR
  naturally produces density forecasts — feed those into VAR-of-yields-and-spreads
  forecasts for VaR / scenario-distribution work.
- *Cheap to refit.* Update the BVAR every week with the latest FRED vintage; the
  closed-form posterior makes this a millisecond computation.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** You have ten macro series moving together (GDP,
inflation, rates, unemployment, spreads, …). How do you forecast all of them
without over-fitting to in-sample noise?

**Core assumptions (in words).**
- A vector autoregression (VAR) is a sensible workhorse: today's values of every
  variable depend on lags of every variable plus noise.
- Most macro series are well approximated by a random walk in the short run, so
  the *prior* should center each variable's own first lag near 1 and everything
  else near 0.
- Closer lags matter more than far ones; cross-variable effects matter less than
  own-variable effects.

**Core modeling technique (in words).** Write down the prior as a set of "fake
data" rows that encode "I believe coefficient X is close to Y with this much
precision." Stack those rows on top of the actual data and run OLS. The
resulting coefficient estimates are the posterior mean under the conjugate prior
— a one-line computation rather than a slow MCMC. Then iterate the fitted VAR
forward to forecast.

**How to read the output.**
- *Coefficients* `A_ℓ`: how much each variable's lag matters for each forecast.
  With Minnesota shrinkage, off-diagonal entries are small and own-first-lag is
  close to 1 for unit-root-like series.
- *Forecasts*: posterior-mean h-step forecast for every variable in the panel,
  with confidence bands. The bands widen with horizon in the proper version
  (forecast-error variance accumulates).
- *Cross-check*: compare to SW's structural forecast — when both agree, high
  confidence in the macro view; when they diverge, dig into why (different
  priors, different model classes, different identification).
