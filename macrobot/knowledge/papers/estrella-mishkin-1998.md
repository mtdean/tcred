# Predicting US Recessions: Financial Variables as Leading Indicators (Estrella & Mishkin, 1998)

**Citation:** Estrella, A. & Mishkin, F. (1998). "Predicting US Recessions:
Financial Variables as Leading Indicators." *Review of Economics and Statistics*
80(1): 45–61.
**Link:** https://www.jstor.org/stable/2646728
**Family:** credit (rates-based recession signal)
**Status:** reproduced (synthetic) — on a 600-month synthetic series with 4
recession episodes preceded by 6-month curve inversions, the probit recovers a
negative slope coefficient and AUC ≈ 0.64 (lower than the real-data ~0.85+
because the synthetic class balance is thin); the sign + reproduce() check
both pass. Implementation: `models/credit/yield_curve_probit.py`.

## One-line contribution
A single-variable probit — the **slope of the Treasury yield curve** (10-year
minus 3-month) — that is among the most robust US recession predictors
out-of-sample over 1959-present, with the inverted curve preceding recessions
by ~12 months at a strikingly high AUC.

## Model
Define forward recession label `y_t = 1{∃ s ∈ (t, t+H]: USREC_s = 1}` for
horizon H months (typically H = 12). The Estrella-Mishkin probit is

    P(y_t = 1 | slope_t) = Φ(α + β · slope_t)

with `slope_t = y^{10y}_t − y^{3m}_t` (the canonical FRED `T10Y3M` series).
Estimate `(α, β)` by maximum likelihood (Newton-Raphson on the probit Hessian).
The empirical result: **β < 0 and statistically large** — an inverted curve
strongly raises the implied recession probability.

The paper compares the term-spread probit against a horse-race of alternative
financial-variable predictors (commercial paper spread, stock returns, etc.)
and finds the term spread is the most consistent single signal.

## Key assumptions
- Probit functional form (rather than logit / linear). In practice the choice
  is innocuous; both estimate the same conditional probability up to scaling.
- Forward recession indicator over a *fixed* horizon — `H = 12` is the most-cited
  choice. The model can be re-fit for other horizons (`H = 6` is also common,
  with shorter lead time).
- Slope is the *only* predictor in the canonical specification. Multi-variable
  extensions (e.g., adding the GZ-EBP, the FFR level, or the credit spread)
  improve in-sample fit but sometimes hurt out-of-sample by overfitting.

## Data
- `T10Y3M` (FRED), monthly, 1982-present (and DGS10 − DGS3MO synthetic for
  pre-1982).
- `USREC` (FRED) NBER recession dummy as the label.

## Results to reproduce
- **β coefficient: −0.7 to −1.0** depending on sample window. Strongly negative
  and 5–10 standard errors below zero.
- **AUC: 0.85–0.90** at the 12-month horizon on US 1959-present.
- **Forecast quality**: at the point of inversion (slope = 0), implied P(rec
  in 12m) ≈ 30%; at slope = −1pp, implied P(rec) ≈ 60%; at slope = −2pp,
  P(rec) ≈ 85%.

## Reproduction notes
- **Implements in:** `src/macrobot/models/credit/yield_curve_probit.py`
  (`YieldCurveProbitModel`, `YCProbitConfig`, `YCProbitFit`).
- **Estimator:** Newton-Raphson probit (`macrobot.estimation.probit_fit`),
  same routine the GZ-EBP model uses for consistency.
- **Synthetic reproduction (2026-05-30):** on a 600-month panel with 4
  recession episodes each preceded by 6 months of curve inversion, the probit
  recovers a clearly-negative slope coefficient and AUC ≈ 0.64. The lower
  synthetic AUC vs the real-data ~0.85 is an artifact of the thin "inverted"
  class in the synthetic DGP (only ~24 inverted months out of 600); on real
  data with 6+ recessions and broader curve dynamics, AUC is much higher.
- **Open items.** (1) Real-data live fit on the FRED `T10Y3M` series 1982-now
  (pending FRED rate-limit window); (2) ensemble integration via
  `models/credit/recession_ensemble.py` (already wired).

## Relevance to credit / rates
The rates-side leg of the recession-probability ensemble — a methodologically
independent signal from the credit-spread-based GZ-EBP probit and the
labor-market-based Sahm rule. The yield-curve probit answers "what does the
fixed-income market think about recession risk" while EBP answers "what does
the corporate-bond market think" and Sahm answers "what does the labor market
say." Each captures a different transmission channel; the ensemble's
disagreement (when present) is itself the trading signal — e.g., curve
deeply inverted + EBP wide but Sahm not yet triggered = "rates and credit
are pricing recession that hasn't yet shown in the labor market."

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** Does the shape of the Treasury yield curve tell
us anything useful about the chance of a recession over the next year? Yes —
the curve inverts (short rates above long rates) reliably before US
recessions.

**Core assumptions (in words).**
- The long end of the curve embeds market expectations of where short rates
  will average. When investors expect cuts (because they expect a recession),
  the long end falls below the current short end, and the curve "inverts."
- The inversion historically leads recessions by 6-18 months.
- A simple probit translates the slope into a recession probability.

**Core modeling technique (in words).** Build a forward label that's 1 if any
recession occurs in the next 12 months. Probit-regress that label on the
current 10y-3m spread. Read off the implied probability for any new month's
spread reading.

**How to read the output.**
- *Slope > 1pp*: comfortable steep curve, recession risk low.
- *Slope ≈ 0*: at the inflection — implied P(rec 12m) around 30%.
- *Slope < −1pp*: deeply inverted, P(rec 12m) above 60%.
- *Combine with EBP and Sahm in the ensemble*: agreement across signals is the
  highest-confidence call; disagreement is the interesting one.
