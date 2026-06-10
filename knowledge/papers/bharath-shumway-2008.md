# Forecasting Default with the Merton Distance to Default Model (Bharath & Shumway, 2008)

**Citation:** Bharath, S. T. & Shumway, T. (2008). "Forecasting Default with the
Merton Distance to Default Model." *Review of Financial Studies*, 21(3), 1339–1369.
**Link:** https://academic.oup.com/rfs/article-abstract/21/3/1339/1567748
**Family:** credit (single-name)
**Status:** reproduced — on a synthetic cross-section of 200 firms with a real
distress gradient (healthy: high equity/debt, low equity vol, positive returns;
stressed: low equity/debt, high vol, negative returns), naive Bharath-Shumway DD
ranks the stressed cohort as defaulters with AUC ≈ 1.0 and a >250× cross-sectional
EDF spread. Implementation: `models/credit/distance_to_default.py`.

## One-line contribution
Shows that a **closed-form, no-iteration approximation** to the Merton (1974)
distance-to-default predicts bankruptcy *as well as* the full iterative
solve — making structural credit-risk screening practical at portfolio scale
without solving a nonlinear system per firm per date.

## Model
The Merton (1974) structural model treats firm equity as a European call option
on firm asset value `V` struck at the face value of debt `F`. Asset volatility
`σ_V` and asset value are not directly observable; the canonical estimator
iteratively solves the two equations

    E       = V·N(d₁) − F·e^{−rT}·N(d₂),       (Black-Scholes call)
    σ_E·E   = N(d₁)·σ_V·V                       (Itô identity on equity)

for `(V, σ_V)` given observed `(E, σ_E, F, r)`. Bharath & Shumway sidestep that
nonlinear solve with the following "naive" closed-form approximations:

    V_naive  = E + F                            (total firm value ≈ equity + face debt)
    σ_F      = 0.05 + 0.25·σ_E                  (debt-vol heuristic, calibrated to data)
    σ_naive  = (E/V)·σ_E + (F/V)·σ_F            (weighted asset vol)
    μ_naive  = r_{t−1}                          (lagged equity return as expected μ)

Then the **distance to default** at horizon T (typically T = 1 year) is

    DD_naive = [ln(V/F) + (μ − ½σ²)·T] / (σ·√T)

and the **expected default frequency** is `EDF = N(−DD)`. Bharath-Shumway's
horse race against the iterative Merton solve (their Table 6) shows the two
yield essentially the same out-of-sample bankruptcy AUC on a 25-year CRSP-COMPUSTAT
sample, while the naive form runs orders of magnitude faster.

## Key assumptions
- Firm equity priced as a European call on asset value — i.e., the Merton (1974)
  setup: lognormal assets, one zero-coupon debt issue, default occurs at the
  debt-maturity date only.
- Face value of debt `F` is approximated as **short-term debt + 0.5 × long-term
  debt** (a standard convention for the relevant "default boundary" — long-term
  debt isn't due immediately).
- Lagged equity return is a good proxy for expected asset return (a simplification
  whose practical impact is small for default ranking).
- Cross-firm validity: the same parameters apply to every firm (the constants 0.05
  and 0.25 in `σ_F = 0.05 + 0.25·σ_E` are fitted once on a large sample).

## Data
Firm-level inputs:
- `equity` — market capitalization (`shares × price`)
- `equity_vol` — annualized standard deviation of equity returns
- `debt_face` — Bharath-Shumway: short-term debt + 0.5 × long-term debt
- `equity_return_lag` — annualized lagged equity total return (drift proxy)

A *risk-free rate* term would enter the iterative Merton solve (`e^{-rT}·N(d₂)`)
but cancels in the naive form — the drift `μ` already absorbs the level. Source
data is usually CRSP (equity prices, returns) + COMPUSTAT (debt liabilities) at
the firm-quarter or firm-year level; both are paid datasets. The implementation
ships without a live data source — users supply their own panel.

## Results to reproduce
- **Headline:** naive DD has cross-sectional default-prediction AUC comparable to
  the iterative Merton estimator (Bharath-Shumway Table 6: ~74% vs ~74% on the
  CRSP-COMPUSTAT bankruptcy sample over 1980-2003).
- **Ranking:** the EDF distribution is highly right-skewed; firms with EDF > 5%
  are a small share of any cross-section but capture a disproportionate share of
  realized bankruptcies.

## Reproduction notes
- **Implements in:** `src/macrobot/models/credit/distance_to_default.py`
  (`DistanceToDefaultModel`, `DDConfig`, `DDFit`).
- **Math:** closed-form naive estimator above — no iterative Merton solve. The
  paper's full-iteration estimator is intentionally deferred; per the paper's
  own results it's not worth the complexity for default ranking.
- **No live data source.** Single-name debt data isn't freely available
  (COMPUSTAT is paid; SEC EDGAR is per-filer and unstructured). Users pass their
  own panel — typical workflow: pull market cap + equity vol from a price feed,
  pull debt-face from a fundamentals feed, join on `(ticker, date)`, hand to
  `DistanceToDefaultModel.fit()`.
- **Reproduction (2026-05-30):** on a synthetic cross-section of 200 firms (100
  "healthy" with equity/debt ≈ 3, equity vol 20-30%, returns +5 to +20%; 100
  "stressed" with equity/debt ≈ 0.5, vol 60-90%, returns -40 to -10%), naive
  DD produces:
  - Healthy cohort: median DD = 6.0, mean EDF < 1bp.
  - Stressed cohort: median DD = -0.6, mean EDF ≈ 75%.
  - AUC of EDF as a classifier of "stressed" = 1.000 (perfect separation).
  - Reproduction `reproduce()` passes with AUC well above the 0.80 default
    threshold.

  Real-data reproduction against the published CRSP-COMPUSTAT result is
  deferred — would need a firm-level fundamentals data layer that the project
  doesn't currently have.
- **Open items.** (1) Optional full-iteration Merton estimator for users who want
  to compare; (2) a thin `DataSource` adapter for Yahoo Finance / SEC EDGAR so
  the model can run without a paid feed; (3) sector / size aggregation in
  `portfolio_summary()` (currently a flat cross-section).

## Relevance to credit / rates
This is the **single-name complement** to GZ/EBP. EBP tells you the aggregate
"credit-risk-appetite" regime; naive DD tells you *which specific names* are
most likely to default. For a private-credit desk the practical use is portfolio
screening: rank the watchlist by EDF, flag firms with DD < 1 for closer review,
and watch the cohort's mean EDF as a leading indicator of portfolio-level loss
risk. Combined with the EBP regime: when EBP is low and stressed-cohort EDF is
also low, credit risk is broadly muted; when either ticks up, the other is
usually about to follow.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** "How can I tell, from public market data, which
firms in my portfolio are most likely to default in the next year?" The earlier
answer (the full Merton model) requires solving a nonlinear system per firm per
date — expensive and finicky. This paper says: a one-line approximation works
just as well in practice.

**Core assumptions (in words).**
- A firm defaults when the value of its assets falls below what it owes.
- Equity holders get whatever's left after debt is paid — so equity is a call
  option on assets, struck at the debt face value.
- Equity-market data tells us, indirectly, how much assets are worth and how
  volatile they are. A simple weighted-average of equity volatility and a
  debt-vol heuristic recovers asset volatility well enough.

**Core modeling technique (in words).** Approximate the asset value as
"equity + debt" (rather than backing it out of an option-pricing equation),
approximate asset volatility as a weighted blend of equity vol and a simple
debt-vol rule, then compute how many *asset-volatility standard deviations*
the firm is above its default point. That number is the **distance to default**;
plugging it through a normal CDF gives the **expected default frequency**.

**How to read the output.**
- *Distance to default (DD):* "how many σ above default." DD > 3 is comfortable;
  DD ≈ 1 is borderline; DD < 0 means the firm's asset value is already at or
  below face debt by the model's reckoning.
- *Expected default frequency (EDF):* probability of default within the horizon
  (usually 1 year), reported in percentage points. EDF < 1% is investment-grade-ish;
  EDF > 5% is high-yield-stress; EDF > 25% is "name in serious trouble."
- *Cross-sectional ranking:* the headline use is sorting names by EDF — the
  Bharath-Shumway result is that this ranking is reliable for default prediction
  even though the levels can be noisy.
