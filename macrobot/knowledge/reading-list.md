# Reading List — Quantitative Macro

Curated index of the most impactful, reproducible quantitative-macro research, ranked
within each family by **value for a buy-side credit/rates desk**. Each entry: citation,
why it matters, key assumptions, data, and the specific result we'd target on reproduction.
Deep notes (when written) live in `knowledge/papers/<slug>.md`. Build order follows
`docs/ROADMAP.md`: term structure → credit → DSGE.

> Standard of evidence: claims resting on a paper carry an exact quote. First pass below
> covers the canonical core plus recent threads; run `/crawl-knowledge` to extend.

---

## A. Term structure / rates  *(Phase 1 — build first)*

### A1. Adrian, Crump & Moench (2013) — *Pricing the Term Structure with Linear Regressions*
- **FRBNY Staff Report 340 / J. Financial Economics.** Link: https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr340.pdf
- **Why it matters:** The workhorse for decomposing yields into expected-short-rate +
  term-premium. Estimable by OLS, fast, and the source of the NY Fed's published term
  premium — a clean reproduction benchmark. Directly relevant to rate-regime calls.
- **Quote:** *"propose a multi-factor affine dynamic term structure model… estimation
  through a series of linear-regressions… can estimate a time-varying term premium, based
  on multiple factors, without imposing non-linear restrictions."*
- **Model:** Affine, no-arbitrage; pricing factors = first ~5 PCs of yields; three-step
  linear regression (factor VAR → return regressions → price-of-risk).
- **Data:** Zero-coupon Treasury yields (e.g. GSW curve), monthly, 1–10y maturities.
- **Reproduce:** 10y term-premium series matches NY Fed ACM (correlation/RMSE within tol).
- **Maps to:** `models/term_structure/acm.py` ✅ (stub in place).

### A2. Diebold & Li (2006) — *Forecasting the term structure of government bond yields*
- **J. Econometrics.** Dynamic Nelson-Siegel.
- **Why it matters:** Lighter level/slope/curvature factor model; strong out-of-sample
  forecasts and an intuitive cross-check on ACM. Easy to reproduce.
- **Model:** Nelson-Siegel (1987) functional form with time-varying factors modeled as
  AR/VAR. **Assumption:** factor loadings fixed by a decay parameter λ.
- **Data:** Unsmoothed Fama-Bliss / CRSP zero yields, monthly.
- **Reproduce:** out-of-sample RMSFE beating a random walk at 6–12m for several maturities.

### A3. Gürkaynak, Sack & Wright (2007) — *The U.S. Treasury Yield Curve: 1961 to the Present*
- **J. Monetary Economics; Fed "GSW" dataset.**
- **Why it matters:** The standard *data input* (daily fitted zero curve) for A1/A2. Not a
  forecasting model — it's the curve everyone reproduces yields against.
- **Reproduce:** rebuild fitted par/zero yields from the published Svensson parameters.

### A4. Krippner / Wu & Xia (2016) — *Shadow-rate term structure models*
- **Why it matters:** Handles the effective lower bound, where affine Gaussian models
  misbehave. Relevant for any sample spanning ZLB regimes (2009–15, 2020–21).
- **Assumption:** short rate = max(shadow rate, lower bound). Reproduce the shadow-rate
  series vs. the published Wu-Xia estimate.

---

## B. Credit & spreads  *(Phase 2)*

### B1. Gilchrist & Zakrajšek (2012) — *Credit Spreads and Business Cycle Fluctuations*
- **American Economic Review 102(4); NBER WP 17021.** Link: https://www.nber.org/papers/w17021
- **Why it matters:** Foundational. Builds the GZ credit-spread index from bond-level data
  and isolates the **Excess Bond Premium** — the single most decision-relevant macro-credit
  signal for this desk; leads recessions.
- **Quote:** *"The predictive content of credit spreads is due primarily to movements in
  the excess bond premium… An increase in the excess bond premium appears to reflect a
  reduction in the risk-bearing capacity of the financial sector."*
- **Model:** Spread = expected-default-risk component + EBP residual; recession-risk probit
  on EBP. **Assumption:** default-risk component captured by issuer/issue characteristics
  (distance-to-default), leaving EBP orthogonal to measured default.
- **Data:** Secondary-market senior unsecured corporate bond spreads (micro-level), Merton
  distance-to-default inputs; monthly.
- **Reproduce:** EBP rises ahead of NBER recessions; recession-probit lead matches Fed
  FEDS-notes updates (https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html).
- **Maps to:** `models/credit/ebp.py` ✅ (stub in place).

### B2. Bernanke, Gertler & Gilchrist (1999) — *The Financial Accelerator in a QGE Framework*
- **Handbook of Macroeconomics.**
- **Why it matters:** The theoretical bridge from credit-market frictions (external finance
  premium) to the business cycle — the structural rationale behind B1 and the credit block
  of DSGE scenario models. **Assumption:** agency costs make the external finance premium
  rise with leverage.

### B3. Krishnamurthy & Vissing-Jorgensen (2012) — *The Aggregate Demand for Treasury Debt*
- **J. Political Economy.**
- **Why it matters:** Convenience/safety premium on Treasuries — informs spread
  decomposition (what part of a "spread" is a safety premium vs. credit risk). Reproduce
  the negative relation between Treasury supply and the AAA-Treasury spread.

### B4. *Understanding the Excess Bond Premium* (2024) — recent reassessment
- Link: https://arxiv.org/html/2412.04063v1
- **Why it matters:** Recent work decomposing/driver-attributing the EBP; a modern check on
  B1's signal and candidate refinements. Flag for `/add-paper`.

---

## C. DSGE / structural  *(Phase 3 — build last)*

### C1. Smets & Wouters (2007) — *Shocks and Frictions in US Business Cycles*
- **American Economic Review 97(3).** PDF: https://mfm.uchicago.edu/wp-content/uploads/2020/07/Smets-Wouters-Shocks-and-Friction-in-US-Business-Cycles.pdf
- **Why it matters:** The canonical estimated medium-scale New Keynesian model; the
  reference point for scenario narratives and shock decompositions. Still a live benchmark.
- **Quote:** *"sticky nominal price and wage setting that allow for backward inflation
  indexation, habit formation in consumption and investment adjustment costs… variable
  capital utilisation and fixed costs in production. The stochastic dynamics is driven by
  seven orthogonal structural shocks."*
- **Model:** Log-linearized NK DSGE; 7 shocks; Bayesian estimation (priors on deep params).
- **Data:** 7 US observables (GDP, consumption, investment, hours, wages, inflation, FFR),
  1966:1–2004:4.
- **Reproduce:** posterior means + monetary-policy-shock IRFs within tolerance of the paper.
- **Maps to:** `models/dsge/smets_wouters.py` ✅ **implemented** — full linearized system +
  numpy linear-RE solver, IRFs, FEVD, Kalman likelihood; solves determinate with canonical
  IRF signs. Deep note `papers/smets-wouters-2007.md`; estimation `scripts/estimate_sw.py`.

### C2. Christiano, Eichenbaum & Evans (2005) — *Nominal Rigidities and the Dynamic Effects of a Shock to Monetary Policy*
- **J. Political Economy.**
- **Why it matters:** The frictions backbone S&W (2007) builds on; identification via
  matching SVAR-estimated responses to a monetary policy shock. Good intermediate target.

### C3. Kaplan, Moll & Violante (2018) — *Monetary Policy According to HANK*
- **American Economic Review.**
- **Why it matters:** Heterogeneous-agent NK — transmission runs through the distribution
  (MPCs, liquidity), changing how rate shocks hit demand and credit. Heavier to solve;
  treat as an advanced extension after C1.

---

## D. Nowcasting / factor models  *(feeder — not a headline family)*

### D1. McCracken & Ng (2016) — *FRED-MD: A Monthly Database for Macroeconomic Research*
- **J. Business & Economic Statistics.**
- **Why it matters:** Standardized 120+ series panel with documented stationarity codes —
  the canonical input for factor/nowcasting models. Already wired as a data source
  (`data/fredmd.py`).

### D2. Giannone, Reichlin & Small (2008) — *Nowcasting: The real-time informational content of macroeconomic data*
- **J. Monetary Economics.** Dynamic-factor nowcasting (the NY Fed Nowcast lineage).
- **Why it matters:** Current-quarter GDP/inflation feeder for the other models.
  **Assumption:** a few common factors drive a large, mixed-frequency, ragged-edge panel.

### D3. *Macroeconomic Forecasting and Machine Learning* (2025) — survey/benchmarks
- Link: https://arxiv.org/html/2510.11008v1
- **Why it matters:** Sets ML challengers (gradient-boosted trees, factor-augmented, deep
  nets) as out-of-sample baselines. Treat ML as challenger models, not headline. Flag for
  `/add-paper` if we add an ML benchmark track.

---

## E. International credit cycles and crises  *(added 2026-12-20; notes in papers/)*

| Paper | Note | Used in |
|---|---|---|
| Drehmann & Juselius (2014) — early warning indicators: credit gap vs DSR | `papers/drehmann-juselius-2014.md` | `credit_cycle_validation.py`, `global_credit_cycle.py` |
| Drehmann, Borio & Tsatsaronis (2012) — the financial cycle (credit + property prices, ~16 years) | `papers/drehmann-borio-tsatsaronis-2012.md` | `global_credit_cycle.py`; build target: a band-pass / turning-point financial-cycle module |
| Schularick & Taylor (2012) — Credit Booms Gone Bust | `papers/schularick-taylor-2012.md` | `crisis_logit.py` (reproduced, AUC 0.68 vs 0.697) |
| Jordà, Schularick & Taylor (2017) — Macrofinancial History and the New Business Cycle Facts (the JST database) | `papers/jorda-schularick-taylor-2017.md` | `data/intl/crises.py` |
| Jordà, Schularick & Taylor (2013) — When Credit Bites Back | `papers/jorda-schularick-taylor-2013.md` | `panel_local_projections.py` (boom hinge, `jst_lp`) |
| Mian, Sufi & Verner (2017) — Household Debt and Business Cycles Worldwide | `papers/mian-sufi-verner-2017.md` | `panel_local_projections.py` (reproduced: sign and size) |
| Jordà (2005) — local projections | `papers/jorda-2005-local-projections.md` | `panel_local_projections.py` |
| Driscoll & Kraay (1998) — panel HAC errors | `papers/driscoll-kraay-1998.md` | `panel_local_projections.driscoll_kraay` (matches statsmodels to 1e-15) |
| Kose, Otrok & Whiteman (2003) — world / region / country factors | `papers/kose-otrok-whiteman-2003.md` | `global_local_factors.py` |
| Laeven & Valencia (2018, 2026) — systemic banking crises database | `papers/laeven-valencia-2018.md` | `data/intl/crises.py` |
| Lo Duca et al. (2017) — ESRB European financial crises database | `papers/lo-duca-et-al-2017.md` | `data/intl/crises.py` |
| Bussière & Fratzscher (2006) — post-crisis bias in early-warning models | `papers/bussiere-fratzscher-2006.md` | `crisis_logit.py` (post-crisis years dropped) |

## Build candidates — status
1. **A1 ACM (2013)** — deep note `papers/adrian-crump-moench-2013.md` ✅; **model
   implemented** (`models/term_structure/acm.py`), synthetic test passing.
2. **B1 Gilchrist-Zakrajšek (2012)** — deep note `papers/gilchrist-zakrajsek-2012.md` ✅;
   **recession-risk probit implemented** (`models/credit/ebp.py`), synthetic test passing,
   validation script `scripts/validate_ebp.py`.
3. **A2 Diebold-Li (2006)** — deep note `papers/diebold-li-2006.md` ✅; DNS model not yet
   built (planned `models/term_structure/dns.py`).

All three filed in `knowledge/consolidated-learnings.md`.

## Sources consulted (first crawl)
- Smets & Wouters (2007), PDF (Chicago MFM) and AER.
- Adrian, Crump & Moench (2013), FRBNY SR340.
- Gilchrist & Zakrajšek (2012), NBER WP17021 / AER; Fed FEDS notes on EBP & recession risk.
- McCracken & Ng (2016) FRED-MD; Giannone-Reichlin-Small (2008) nowcasting.
- Recent threads: arXiv 2412.04063 (EBP), arXiv 2510.11008 (ML forecasting survey).
