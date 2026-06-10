# Modeling Methodology

The shared patterns behind the core quantitative-macro models, plus one-paragraph summaries
of the anchor models. Written so the patterns transfer to new models, not just these three.

## The recurring three-move pattern
1. **Factors first.** Compress the data to a few interpretable factors (principal components
   of the yield curve; a default-risk factor for spreads; structural shocks for DSGE).
2. **Dynamics second.** Model how those factors evolve with a simple, transparent process —
   usually a VAR(1) or AR(1). Forecasting the object = forecasting the factors.
3. **Estimation as regression.** Where possible, turn slow nonlinear estimation into OLS.
   It's faster, transparent, and reproducible. Impose structure (no-arbitrage) only where it
   buys you an interpretable decomposition.

## Two flavors of model, used together
- **Structural / no-arbitrage** (e.g. ACM, DSGE): lets you *decompose* an observed price into
  economically meaningful parts (expectations vs. term premium; shock contributions).
- **Descriptive / reduced-form** (e.g. dynamic Nelson-Siegel, ML challengers): often forecasts
  as well or better, and serves as a **cross-check** on the structural model's fit.

## Outputs that matter
The deliverable is almost never the fitted level — it's the **decomposition**:
- *Term premium* vs. *expected average short rate* (rates).
- *Excess bond premium* vs. *default-risk component* (credit).
- *Shock contributions* (structural narratives).
Premium/appetite components tend to **lead** the cycle; watch them, not just the level.
Always ask: *did the expectations part move, or the premium part?* — the credit implication
is often opposite.

## Anchor model summaries

### ACM (Adrian-Crump-Moench 2013) — affine term structure
A no-arbitrage model estimated in three OLS steps (factor VAR → bond-return regression →
back out affine prices of risk), then an affine recursion prices every maturity. Setting
risk prices to zero gives the expectations curve; the difference is the term premium. Inputs:
zero-coupon Treasury yields on a monthly maturity grid. Repro target: NY Fed published term
premium.

### Gilchrist-Zakrajšek (2012) — Excess Bond Premium
Build a clean per-bond spread over a synthetic cash-flow-matched Treasury, regress spreads on
a Merton distance-to-default and bond characteristics; the average residual is the Excess Bond
Premium — a read on credit supply / risk appetite that leads recessions. Feed it into a
recession probit. Repro target: EBP leads NBER recessions; Fed FEDS-note recession-risk lead.

### Diebold-Li (2006) — dynamic Nelson-Siegel
Fix the curve's decay parameter (λ=0.0609) so the three factors — level, slope, curvature —
are estimated by per-period OLS; forecast each factor with an AR(1) and rebuild the curve.
Descriptive cross-check on ACM. Repro target: 6–12m forecast RMSFE beats a random walk.

## Data discipline
- Prefer real-time / vintage data (ALFRED, FRED-MD) for any backtest. Stamp every forecast
  with its data vintage and run timestamp; append, never overwrite.
- Centralize transforms (log-diff, standardize, FRED-MD tcodes); no model re-implements them.
- No network in tests — use cached fixtures or simulated data with a known answer.
