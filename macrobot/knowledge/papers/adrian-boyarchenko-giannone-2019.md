# Vulnerable Growth (Adrian, Boyarchenko & Giannone, 2019)

**Citation:** Adrian, T., Boyarchenko, N., & Giannone, D. (2019). "Vulnerable Growth." *American Economic Review*, 109(4), 1263–1289. (Drafts: NY Fed Staff Report 794; NBER EFG 2016.)
**Link:** https://doi.org/10.1257/aer.20161923 · draft: https://conference.nber.org/confer/2016/EFGf16/Adrian_Boyarchenko_Giannone.pdf
**Family:** credit
**Status:** summarized → build target `models/credit/gdp_at_risk.py`

## One-line contribution

GDP-at-Risk: the *entire conditional distribution* of future GDP growth, estimated by
quantile regression on financial conditions — showing that downside tail risk to growth
varies dramatically with financial conditions while the upside barely moves, so "the
forecast" should be a skewed distribution, not a point.

## Model

Quantile regression (Koenker-Bassett 1978) of future GDP growth on current conditions:

> "the regression slope βτ is chosen to minimize the quantile weighted absolute value of
> errors: βτ = argmin Σ ( τ·1(yt≥xtβ)|yt−xtβτ| + (1−τ)·1(yt<xtβ)|yt−xtβτ| ) (1)"

> "The predicted value from that regression is the quantile of yt conditional on xt:
> Q_{yt|xt}(τ) = xt βτ. (2)"

- `y` = average annualized real GDP growth over the next h quarters (h = 1, 4).
- `x` = constant + financial conditions (NFCI) + economic conditions (CFNAI in the
  draft; current GDP growth in the AER version) — the financial-conditions term does
  the work either way: "the regression slopes for NFCI do not change signiﬁcantly when
  the CFNAI is included as well in the regression, indicating that most of the
  explanatory power of future GDP vulnerability arises from the information content of
  ﬁnancial conditions."
- Second step: per quarter, the five fitted quantiles are smoothed by "interpolating
  between the estimated quantiles using the skewed t-distribution," turning the
  quantile function into a full density (skewness/entropy/expected-shortfall metrics
  follow). Our v1 reports the raw quantiles; the skew-t smoothing is a later increment.

## Key assumptions

- **Linear-in-conditions quantiles:** each conditional quantile is a linear function of
  the regressors (different slope per quantile — that's where the asymmetry lives).
- **The headline empirical asymmetry:** "The estimated lower quantiles of the
  distribution of GDP growth exhibit strong variation as a function of ﬁnancial
  conditions, while the upper quantiles are stable over time."
- **Financial vs economic conditions:** "economic conditions forecast the median of the
  distribution but do not contain information about the other quantiles."
- **Nonlinearity is in the tail, by construction:** "the relationship of NFCI with GDP
  growth exhibits very pronounced [nonlinearity]" — captured by letting slopes differ
  across τ, not by nonlinear regressors.

## Data

- Quarterly, **1973Q1 onward** ("The data for the NFCI starts in January 1973, which we
  use as starting point for our empirical investigation").
- Real GDP growth (annualized %, BEA via FRED `GDPC1`); **NFCI** (Chicago Fed, weekly →
  quarterly average; FRED `NFCI`); CFNAI in the draft (we use current GDP growth per
  the AER spec — both are in our FRED layer).

## Results to reproduce

1. **Slope asymmetry (the paper's Figure 4 fact):** "The regression slopes change
   dramatically for NFCI across the quantiles … The slopes are most diﬀerent from the
   linear benchmark for the lower quantiles." Reproduce qualitatively on real data:
   NFCI slope at τ=0.05 strongly negative, monotonically attenuating toward τ=0.95
   (≈ 0 / insignificant).
2. **Synthetic reproduction target (offline test):** simulate a location-scale model
   `y = α + βx + (1 + γ·x)·σ·ε`, ε ~ N(0,1) with γ < 0 (worse conditions widen the
   downside) — the population quantile slope is **β + γ·σ·z_τ**, so QR estimates at
   τ ∈ {0.05, 0.95} must recover the analytic slopes within tolerance (±0.15 on n=2000)
   and reproduce the lower-quantile-steeper pattern.
3. **Lower-tail dynamics:** "While the lower quantiles vary signiﬁcantly over time, the
   upper quantiles are stable" — on real data, std(Q05_t) ≫ std(Q95_t).

## Reproduction notes

- Estimator: pinball-loss minimization. Use `statsmodels` `QuantReg` (pinned dep);
  n≈210 quarterly obs × 3 params is trivial.
- Module: `src/macrobot/models/credit/gdp_at_risk.py`; emits per-horizon conditional
  quantiles (`gar_h{1,4}_q{05,25,50,75,95}`) evaluated at the latest observed
  conditions. Wire `gar_h4_q05` into `synthesis/regime_view` evidence as the
  downside-risk number; it is a distribution, not a point forecast, so it joins the
  ensemble view as context rather than a point member.
- Watch units: ABG use annualized average growth over the horizon.

## Relevance to credit / rates

This is the closest thing macro has to a credit-desk risk metric: the 5th percentile of
future GDP growth conditioned on *today's* financial conditions — i.e., what the macro
downside looks like when spreads/funding tighten, which is when a credit book bleeds.
It complements the recession-probability ensemble (binary event risk) with a *severity*
measure, and its asymmetry result is the formal version of "credit sells off faster than
it rallies." Downside-entropy/GDP-at-Risk is also the standard IMF GFSR framing, so the
output is directly comparable to policy-institution publications.

---

## Plain-English filing

**Core assumptions (in words).** Future growth doesn't have one "expected" path with
symmetric noise — the whole menu of possible outcomes shifts shape with the financial
weather. Each slice of that menu (the bad-case 5th percentile, the median, the good-case
95th) is allowed its own straight-line relationship with today's financial conditions.
The data then show the bad-case line is steep (tight conditions → much worse bad case)
while the good-case line is nearly flat — good outcomes are capped, bad ones aren't.

**Core modeling technique (in words).** Quantile regression: instead of fitting a line
through the middle of the data (ordinary regression), fit one line per percentile by
penalizing over- and under-shooting asymmetrically. Run it for the 5th/25th/50th/75th/
95th percentiles of growth one and four quarters out, on today's financial-conditions
index and current growth. Optionally smooth the five fitted points into a full bell
(well, skewed-bell) curve.

**How to read the output.** The number that matters is the conditional 5th percentile —
"GDP-at-Risk": if financial conditions stay where they are, the worst plausible
(1-in-20) growth outcome over the next year is X%. When financial conditions tighten,
watch that number fall while the median barely moves — that divergence *is* rising
downside risk, and it leads credit losses. A stable 95th percentile is normal; a moving
one is noise, not signal, per the paper.
