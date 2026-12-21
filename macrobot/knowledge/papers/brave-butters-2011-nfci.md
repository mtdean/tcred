# National Financial Conditions Index (Brave & Butters, 2011; Brave & Kelley 2017 update)

**Citation:** Brave, S. & Butters, R. (2011). "Monitoring Financial Stability:
A Financial Conditions Index Approach." *Chicago Fed Economic Perspectives*,
Q1 2011.
**Companion:** Brave, S. A. & Kelley, D. (2017). "Introducing the Chicago Fed's
New Adjusted National Financial Conditions Index." *Chicago Fed Letter* 386.
**Link:** https://www.chicagofed.org/research/data/nfci/about
**Family:** credit (financial-conditions composite)
**Status:** reproduced — on a synthetic 400-month panel with two GFC-style
NFCI spikes and aligned NBER-style recession dummies, the regime classifier
correctly labels the spike windows as `tight`/`stressed`, the one-variable
recession probit recovers a positive NFCI coefficient with AUC > 0.60, and
the packaged `reproduce()` passes the AUC ≥ 0.55 default tolerance.
Real-data live reproduction (1971-now) pending a clean FRED pull. Implementation:
`models/credit/nfci.py`.

## One-line contribution
A weekly composite of ~105 financial-market indicators (money-market spreads,
equity vol, credit spreads, household-debt delinquencies, leverage,
intermediary capital, …) collapsed to a single z-scored number that's one of
the cleanest, most decision-relevant summaries of "where are financial
conditions right now" — and a top-tier single-variable recession predictor.

## Model
The NFCI is constructed via **dynamic factor model** (Doz-Giannone-Reichlin
2012 / Stock-Watson 2002 style) on the 105 input indicators. The Chicago Fed
publishes the resulting series weekly with their methodology paper; we
**consume the published series rather than reconstructing it** — building the
DFM ourselves requires Compustat / TRACE / SLOOS data feeds we don't have, and
the marginal value of an independent reconstruction is small given the Fed's
release frequency.

What this module does on top of the published series:
1. **Regime classification.** Five buckets keyed off NFCI z-score thresholds
   that match the Chicago Fed's own published convention:
   - `very_easy`: NFCI < −1.0 (loosest 16% of historical readings)
   - `easy`:      NFCI < −0.5
   - `neutral`:   −0.5 ≤ NFCI ≤ +0.5
   - `tight`:     NFCI > +0.5
   - `stressed`:  NFCI > +1.0 (tightest 16% of historical readings; matches
     the GFC, COVID, 2022 inflation-shock peaks)
2. **One-variable recession probit** on NFCI alone (same probit machinery as
   the GZ-EBP and yield-curve probits). At the 12-month horizon, the NFCI probit
   typically AUCs at ~0.85+ on real US data — high enough that NFCI is a
   methodologically independent 4th component for the recession ensemble (its
   105 inputs barely overlap with EBP's GZ residual or with the 10y-3m slope).

## Key assumptions
- The Chicago Fed's NFCI methodology is reasonably stable across vintages.
  (True — methodology revised in 2017 with the ANFCI; updates documented.)
- Z-score thresholds in NFCI units translate to comparable regime calls
  across time. (True — series is constructed to mean 0 / std 1 by design.)
- Probit functional form for the recession map. (Same convention as the
  other recession probits in the stack.)

## Data
- `NFCI` (FRED), weekly, 1971-present — the headline series.
- `ANFCI` (FRED), weekly — Brave-Kelley 2017 *adjusted* variant that strips
  the current-macro-activity contribution so it doesn't double-count with
  macro signals when used as a leading indicator.
- `NFCIRISK`, `NFCICREDIT`, `NFCILEVERAGE`, `NFCINONFIN` — subindices that
  decompose NFCI into "what is doing the moving" (default config pulls
  `NFCIRISK` alongside the headline; the rest are optional).
- `USREC` (FRED) NBER recession dummy for the probit fit.

## Results to reproduce
- **Regime classification matches historical episodes**: NFCI > +1 captures
  the 1973-75, 1981-82, 1990-91, 2001, 2007-09 (GFC, peak ~+4.5σ), and 2020
  (COVID, peak ~+8σ) stress windows.
- **NFCI-only probit AUC ≈ 0.85** at the 12-month horizon on US 1971-present.
- **Positive probit coefficient on NFCI** (tighter NFCI → higher recession
  probability), with the coefficient ~10 standard errors above zero.

## Reproduction notes
- **Implements in:** `src/macrobot/models/credit/nfci.py`
  (`NationalFinancialConditionsIndexModel`, `NFCIConfig`, `NFCIFit`,
  `REGIME_LABELS`).
- **No DFM reconstruction.** We consume the Fed's published series rather
  than rebuilding the underlying factor model — see "Model" above.
- **Synthetic reproduction (2026-05-31)**: 400-month panel with two GFC-style
  spikes (peak NFCI ~+2σ) and recession dummies during the windows. Regime
  classifier labels the spike months as `tight`/`stressed`; probit recovers a
  clearly positive NFCI coefficient and AUC > 0.60; `reproduce()` passes.
- **Wired into:** the recession ensemble (`models/credit/recession_ensemble.py`)
  as an optional 4th component (`include_nfci=True` by default); the synthesis
  layer's `regime_view` surfaces `evidence["nfci_z"]` and the NFCI ensemble
  component when both ensemble and NFCI are in the store.
- **Open items.** (1) Real-data live reproduction on FRED 1971-now (pending
  FRED rate-limit window); (2) optional subindex regime classification
  (which *kind* of stress is driving NFCI — credit, leverage, risk, nonfinancial);
  (3) ANFCI vs NFCI selection logic for users who want pure financial-stress
  signal that strips macro confounding.

## Relevance to credit / rates
This is the single best public-data "financial conditions" summary a
credit/rates desk can read in under a second. Practical uses:
- *Regime label*: `tight`/`stressed` calls the question on whether the desk
  should be reducing risk; `easy`/`very_easy` is a "carry on" or
  "look-for-overshoot" signal.
- *Ensemble cross-check*: when EBP, yield-curve, Sahm, and NFCI all agree on
  recession risk, high confidence. When NFCI is tight but the others aren't,
  it's often a leading signal that the broader credit ensemble is about to
  follow.
- *Subindex decomposition*: `NFCIRISK` rises ahead of risk-asset selloffs;
  `NFCICREDIT` rises with bond-market stress; `NFCILEVERAGE` rises when
  intermediary balance sheets tighten. Useful for "what flavor of stress is
  this" attribution when NFCI moves.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Hundreds of indicators bear on "how tight or
easy are financial conditions right now" (bond spreads, equity vol, mortgage
rates, money-market spreads, leverage). How do you summarize all of them in
a single number that tells you whether to be risk-on or risk-off?

**Core assumptions (in words).**
- Most of the comovement in those 105 indicators is captured by a small
  number of common factors.
- The first (and dominant) common factor is best interpreted as overall
  "financial conditions tightness" — and z-scoring it so 0 = long-run normal
  / +1 = one std tighter / −1 = one std looser gives a directly readable
  regime indicator.
- The Chicago Fed handles the heavy lifting (factor extraction, weekly
  updates); we just consume and label.

**Core modeling technique (in words).** A *dynamic factor model* on the 105
indicators extracts the dominant common driver. The Fed publishes the
resulting weekly series. We wrap it with five clear regime buckets at the
canonical z-score thresholds, and additionally fit a one-variable
recession-probability model on top so NFCI can serve as a 4th independent
component of the recession ensemble.

**How to read the output.**
- *NFCI level*: positive = tight, negative = easy. > +1 = stressed (GFC
  territory); < −1 = very easy (post-pandemic stimulus).
- *Regime label*: which of five buckets the current reading sits in.
- *Implied P(recession 12m)*: the one-variable probit prediction — typically
  10-30% when NFCI is around 0, jumps above 50% when NFCI > +1.
- *Ensemble*: combine with EBP/yield-curve/Sahm via
  `RecessionEnsembleModel` for the most-defensible call.
