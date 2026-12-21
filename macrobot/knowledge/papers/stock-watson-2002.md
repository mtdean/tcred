# Macroeconomic Forecasting Using Diffusion Indexes (Stock & Watson, 2002)

**Citation:** Stock, J. H. & Watson, M. W. (2002). "Macroeconomic Forecasting Using
Diffusion Indexes." *Journal of Business & Economic Statistics*, 20(2), 147–162.
**Link:** https://www.jstor.org/stable/1392266
**Family:** nowcasting
**Status:** reproduced — on a 12-series quarterly FRED panel (1960-present, 256 obs),
the first 3 factors explain 73% of standardized-panel variance and the GDP-growth
bridge equation achieves in-sample R² = 0.88; nowcast on the most recent quarter
matches the realized real-GDP Δlog within ~15bp. See
`models/nowcasting/dfm.py` + `tests/test_dfm.py`.

## One-line contribution
Replaces dozens of individual predictors with a small number of latent **diffusion
indexes** (= principal components of a large macro panel) and shows they forecast
GDP and inflation as well as the underlying series — sidestepping the curse of
dimensionality and the over-fitting that plagues bivariate forecasting regressions.

## Model
For a panel of `N` standardized macro indicators `X_t` (T × N), assume

    X_{i,t} = λ_i' F_t + e_{i,t}

with `F_t` a small (K-dim) latent factor vector and `e_{i,t}` idiosyncratic noise.
Stock & Watson estimate `F_t` by **principal components** on the (zero-mean,
unit-variance) panel: take the SVD `X = U S V'` and keep `F = U[:, :K] · S[:K]`,
`Λ = V[:, :K]`. The factor dynamics are summarized by a VAR(1):

    F_t = c + A F_{t-1} + v_t

Forecasting a target `y_t` (real GDP growth, inflation, …) is a 1-line OLS:

    y_t = β_0 + β' F_t + ε_t        (the "bridge equation")

The h-quarter-ahead forecast iterates the VAR `h` steps and plugs into the bridge.
The *nowcast* is the bridge evaluated at the most recent factor state — pulled
through the latest data on every series.

## Key assumptions
- Approximate factor structure: `λ_i' F_t` captures the common comovement; `e_{i,t}`
  is *weakly* dependent across i and t (allows small cross-correlations).
- Idiosyncratic errors weak enough that PCA is a consistent factor estimator as
  `N, T → ∞` jointly (Bai & Ng 2002 conditions).
- Linear bridge equation — no time-varying parameters in the baseline model.

## Data
A wide quarterly or monthly panel of macro indicators. The canonical "FRED-MD"
(monthly, ~134 series) and "FRED-QD" (quarterly, ~250 series) datasets, maintained
by McCracken & Ng, are the standard public panels; each series ships with a
**stationarity transform code** (Δ, Δlog, etc.) so the panel can be reduced to a
balanced stationary form before PCA. Our implementation pulls a curated 12-series
quarterly subset directly from FRED (real GDP, PCE, investment, IP, payrolls,
unemployment, housing starts, CPI, PCE-deflator, FFR, 10y, BAA) when run live;
the math is identical to the full FRED-QD panel, just narrower.

## Results to reproduce
- The first ~3-5 factors should explain a majority of the variance of a wide
  macro panel — the "diffusion index" idea is that activity, prices, and rates
  decompose into a handful of common drivers.
- A factor-based bridge equation should forecast GDP / inflation at least as well
  as the best bivariate AR-with-leading-indicator regressions (Stock-Watson 2002
  Table 4 and Figure 1).

## Reproduction notes
- **Implements in:** `src/macrobot/models/nowcasting/dfm.py`
  (`DynamicFactorModel`, `DFMConfig`, `DFMFit`).
- **Estimator:** static PCA via SVD on the standardized balanced panel — the
  reduced-form Stock-Watson 2002 estimator, not the Kalman-filter EM-style
  Bańbura-Modugno (2014) estimator. Trade-off: we lose proper mixed-frequency
  (monthly + quarterly) handling, so the current implementation aggregates
  everything to quarterly via `.resample("QE").last()` before fitting. Real-time
  vintage tracking (ALFRED) is also deferred — `from_fred` pulls latest-vintage data.
- **Diagnostics shipped:** `factor_var_share` (cumulative explained variance of the
  first K factors), `bridge_r2` (in-sample R² of `target ~ β'F`), `bridge_residual_std`
  (for the ±1.96σ confidence bands on forecast paths).
- **Reproduction (2026-05-30):** 12-series FRED panel, 1960-2024 quarterly →
  K=3 factors explain 73% of variance; GDPC1 (Δlog) bridge R² = 0.88; bridge
  residual std ≈ 36 bp/q; nowcast on the latest quarter matches the actual
  Δlog within ~15 bp. Factor loadings are textbook: F1 = real activity (positive
  on UNRATE, negative on GDP/PCE/INDPRO/PAYEMS), F2 = prices (CPI/PCE-deflator),
  F3 = monetary (FFR/10y/BAA).
- **Open items.** (1) Mixed-frequency Kalman-filter (Bańbura-Modugno) so monthly
  series carry full information through the current quarter; (2) real-time
  vintage support via ALFRED so the nowcast reflects only data the user would
  have seen at a given point in time; (3) full FRED-MD/QD ingest with the
  published transform codes.

## Relevance to credit / rates
Foundational *data feeder* rather than a credit/rates view in its own right: it
gives every other model (SW, ACM, EBP) a clean current-quarter estimate of GDP,
inflation, and the broader macro state rather than working off a stale
last-published quarter. For a credit/rates desk the practical wins are (a) faster
detection of slowdowns (nowcast moves with monthly indicators, not with the
quarterly GDP release), and (b) a coherent set of factors that can drive
scenarios — e.g., "the activity factor is at -2σ" is a sharper input than the
raw 12-series snapshot.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Hundreds of macro indicators come out every month
(payrolls, retail sales, industrial production, housing starts, surveys, …). They
mostly move together — when the economy weakens, almost everything weakens. So
how do you summarize all of them into a small number of "where the economy is"
indexes you can actually use to forecast?

**Core assumptions (in words).**
- Behind the dozens of indicators is a small set of common factors (a few hidden
  numbers that drive most of the comovement) plus indicator-specific noise.
- The factors evolve smoothly — what they were last quarter predicts what they'll
  be this quarter.
- Once you have the factors, forecasting GDP or inflation is just a regression on
  those few numbers, instead of an unwieldy regression on every indicator.

**Core modeling technique (in words).** Standardize every indicator so they're on
the same scale, then take a *principal-components decomposition* to extract the
few "directions" along which the indicators move together. Those directions are
the factors. Then run two simple OLS regressions: (1) a VAR on the factors to
forecast where they're headed, and (2) a regression of GDP (or inflation) on the
factors to translate a factor forecast into a GDP forecast.

**How to read the output.**
- *Factor 1 ("activity"):* usually loads positively on output, employment, IP, and
  negatively on unemployment — a clean "real economy" gauge.
- *Factor 2 ("prices"):* usually loads on CPI, deflator, sometimes rates.
- *Bridge equation:* tells you how much each factor shifts the GDP / inflation
  forecast. A 1-standard-deviation rise in the activity factor implies roughly
  X% more GDP growth this quarter.
- *Nowcast:* the latest factor reading run through the bridge — your "where is
  GDP this quarter, given everything that's printed so far" estimate.
