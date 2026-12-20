# Household Debt and Business Cycles Worldwide (Mian, Sufi & Verner, 2017)

**Citation:** Mian, A., Sufi, A., & Verner, E. (2017). "Household Debt and Business Cycles Worldwide." *Quarterly Journal of Economics*, 132(4), 1755–1817. (Drafts: NBER Working Paper 21581, September 2015; author draft dated January 2016.)
**Link:** https://doi.org/10.1093/qje/qjx017 · NBER WP: https://www.nber.org/papers/w21581 · full text read for this note: https://bfi.uchicago.edu/wp-content/uploads/MianSufiVerner_worlddebt-1.pdf
**Family:** credit
**Status:** reproduced (sign and significance) in `src/macrobot/models/credit/panel_local_projections.py`, `PanelLocalProjectionsModel.reproduce()`. The size of the effect is comparable but not tested; see Results to reproduce.

> **Source caveat.** NBER refused scripted PDF downloads (HTTP 403) and the QJE version is
> paywalled. All body quotes, tables and numbers come from the **January 2016 author draft**
> hosted by the Becker Friedman Institute (URL above). The QJE version may differ in wording,
> numbers and pagination. The one exception is the abstract quoted under One-line contribution,
> which is copied from the NBER abstract page (https://www.nber.org/papers/w21581). That abstract
> is the revised one (it mentions mortgage spreads), so it is closer to the published paper.
> Square brackets inside a quote mark a math fraction that PDF extraction split apart.
> Page numbers are the draft's printed numbers (PDF page = printed + 1). Ligatures and
> end-of-line hyphenation in the extracted PDF text are normalized; the words are unchanged.

## One-line contribution

Across about 30 countries from 1960 to 2012, a rise in household debt to GDP over three years
predicts lower GDP growth and higher unemployment over the following three years. This is the
opposite of what a permanent-income or productivity-news model implies, and it is the
"household leverage build-up predicts busts" fact behind our cross-country credit-cycle work.

> "An increase in the household debt to GDP ratio in the medium run predicts lower subsequent
> GDP growth, higher unemployment, and negative growth forecasting errors in a panel of 30
> countries from 1960 to 2012." (NBER abstract; https://www.nber.org/papers/w21581)

## Model

**Simple local projection (Jordà 2005), eq. (1), p. 7.** Our transcription, since PDF
extraction flattens the sub- and superscripts:

    Δy_{t+h} = α^h + β^h_HH · Δ_k d^HH_t + ε_t,    Δy_{t+h} = y_{t+h} − y_t,  y = log GDP

> "We adopt the local projections method introduced by Jordà (2005) to analyze the predictive
> relationship between changes in debt and subsequent macroeconomic variables." (p. 7)

**Full panel specification, eq. (7), pp. 12–13** (our transcription):

    Δ_h y_{i,t+h} = α^h_i + β^h_HH Δ_3 d^HH_{i,t−1} + β^h_F Δ_3 d^F_{i,t−1} + X'_{i,t−1} Γ^h + ε_{it}

> "where αi are country fixed effects, ∆3 refers to the difference over 3 years, i.e.,
> ∆3dHH it = (dHH it − dHH it−3), dHH it and dF it correspond to the household debt to GDP ratio
> and the non-financial firm debt to GDP ratio, respectively, and h = 1, 2,... is the forecast
> horizon." (p. 13)

- **The regressor is lagged one year:** "We lag the right hand side variables by one year to
  leave some gap before we start estimating the IRF." (p. 13) So the debt change runs from the
  end of t−4 to the end of t−1, and the outcome runs from t to t+3 (Table 3 notes, p. 43).
- **Why three years:** pooled AR(5) models of annual debt changes show "an initial unit impulse
  to [∆HHD/Y] is amplified for three to four years before dying out" (p. 14). Then: "In the
  analysis that follows, we set k = 3" (p. 14).
- **Controls:** country fixed effects, plus in columns 5–6 of Table 3 three lags of annual GDP
  growth (∆y_{i,t−1}, ∆y_{i,t−2}, ∆y_{i,t−3}); the unemployment table adds three lags of ∆u
  (Table 5, col. 3). There are no year fixed effects in the baseline: "In our initial set of
  results, we do not include year fixed effects. We believe that the global time series of
  household debt is of independent importance." (p. 15)

## Key assumptions

- **Predictive, not causal:** "The IRF estimated in equation (1) does not necessarily represent
  a causal response of output to a change in debt." (pp. 7–8) The credit-supply reading rests on
  the instrumented spread regressions (Section 5), not on the LP itself.
- **Inference: country clustering, not Driscoll-Kraay.** "In all specifications, standard
  errors are clustered at the country level to allow for arbitrary correlation between errors
  within countries. In particular, this accounts for residual autocorrelation induced by the
  overlapping observations." (p. 15) Robustness: the non-overlapping every-third-year sample gives
  similar results (Table 4, col. 6).
- **Nickell bias is not a concern** in their long panel: "Although we do not believe that this
  Nickell bias is a serious concern in our long panel (the average sample length is 23 years),
  we report similar results for the sample of non-overlapping observations using the Arellano
  and Bond (1991) GMM estimator that addresses this bias." (p. 15) The Arellano-Bond estimate is
  −0.32 (Table 4, col. 7).
- **Scaling by GDP:** the paper also scales by base-year GDP, (HHD_{t−1} − HHD_{t−4}) / Y_{t−4},
  to rule out denominator effects. The coefficient is −0.298 (Table 4, col. 9), against −0.337 in
  the baseline.

## Data

- **Annual, unbalanced panel of 30 countries, 1960–2012:** "The data are annual and range from
  1960 to 2012, providing over 900 country-years before taking differences." (p. 6) Table 1
  (p. 41) lists the countries: Australia, Austria, Belgium, Canada, Czech Republic, Denmark,
  Finland, France, Germany, Greece, Hong Kong, Hungary, Indonesia, Ireland, Italy, Japan, Korea,
  Mexico, Netherlands, Norway, Poland, Portugal, Singapore, Spain, Sweden, Switzerland,
  Thailand, Turkey, United Kingdom and United States. Start years range from 1960 (Italy, US) to
  2002 (Ireland).
- **Debt:** "Outstanding credit to households and non-financial corporations are from the BIS's
  "Long series on credit to the private non-financial sector" database." (p. 6) China, India,
  South Africa and Luxembourg are excluded (footnote 6, p. 6).
- **Summary statistics (Table 2, p. 42):** Δ3(HHD/Y) has N = 695, mean 4.58 pp and SD 6.24 pp.
  Δ3y has mean 8.40 and SD 6.56. Δ3u has N = 662 and SD 2.43.
- **Unemployment:** national series, with a robustness check on the OECD harmonized subsample
  (Table 5, col. 5).

## Results to reproduce

1. **GDP, h = 3 years (headline).** The Table 3, col. 4 coefficient on Δ3(HHD/Y)_{t−1} is
   **−0.337** (SE 0.0675, clustered by country, N = 695). With col. 5 lagged-growth controls it
   is −0.333 (0.0641).
   > "The magnitude of the negative correlation is large, with a one standard deviation increase
   > in the change in household debt to GDP ratio (6.2 percentage points) associated with a 2.1
   > percentage point lower output three years out." (p. 15)
   Check: 0.337 × 6.24 ≈ 2.1.
2. **Unemployment, h = 3 years.** The Table 5, col. 2 coefficient is **+0.132** (SE 0.0320,
   N = 662). It is 0.105 with lagged Δu controls (col. 3), 0.133 pre-2000 and 0.150 on the OECD
   harmonized sample.
   > "A one standard deviation increase in [∆3 HHDit−1/Yit−1] (6.2%) predicts 0.82 percentage point
   > higher unemployment rate, which is one third a standard deviation of the left hand side
   > variable." (p. 19)
3. **Firm debt does not predict GDP.** The Δ3(FD/Y) coefficient on GDP is −0.041 and
   insignificant (Table 3, col. 4): "this negative correlation is entirely driven by the growth
   in household debt" (p. 15). It does weakly predict unemployment (+0.036, Table 5).
4. **Shape:** the IRF deepens with the horizon (Figure 2): "the magnitude of the relation
   increases over time" (p. 16). Per-country estimates are negative in 24 of 30 countries
   (p. 17).

**Our targets and tolerances.**
- *Sign test (implemented):* `reproduce()` requires the t-stat on household credit/GDP (3-year
  change) to be ≥ 1.65 for the 12-quarter-ahead unemployment change, core spec. The report
  target is 3.0 ± 1.35. Our result is **t = 3.64, passed** (`docs/panel_local_projections.md`).
- *Size (not automated):* MSV give +0.82 pp unemployment per one SD (6.2 pp) over 3 years. Ours
  is **+0.98 pp per one SD after 12 quarters (t 3.6)** on a ~29-country quarterly panel. On the
  long-run JST annual panel (`jst_lp`, 18 countries, 1950–2020), one SD of the 3-year change in
  household loans/GDP gives **real GDP per capita −2.49 % and unemployment +0.36 pp after 5
  years**. At 3 years it gives −1.26 % and +0.08 pp, against MSV's −2.1 pp GDP and +0.82 pp
  unemployment. Our SDs are pooled SDs of *our* samples, not MSV's 6.2 pp, so compare only signs
  and rough magnitudes. A reasonable band for the quarterly unemployment response at h = 12 is
  0.4–1.5 pp per SD.

## Reproduction notes

- **Module:** `src/macrobot/models/credit/panel_local_projections.py`.
  `PanelLocalProjectionsModel` is the quarterly panel (BIS/IMF/OECD via `data/intl`), and
  `jst_lp()` is the annual Jordà-Schularick-Taylor panel. Method notes are in
  `docs/panel_local_projections.md` and `docs/INTERNATIONAL_ARCHITECTURE.md`.
- **What matches MSV:** a Jordà LP with country fixed effects; the regressor is the 3-year change
  in household credit/GDP, lagged one period (one quarter for publication delay in the quarterly
  panel); the dependent variable is the cumulative change y_{t+h} − y_{t−1}; lags of the
  outcome's change are controls (4 quarterly lags, 2 annual lags in `jst_lp`, against MSV's 3
  annual lags); NFC credit enters in the same regression.
- **Where we differ (by design):**
  1. *Frequency and horizon.* Ours is quarterly with h = 1..12 quarters; MSV is annual with
     h = 3 years.
  2. *Units.* Our regressors are standardized to pooled mean 0 / SD 1, so β is "per one SD".
     MSV report per pp and convert using SD 6.2.
  3. *Extra regressors.* Our core spec adds the BIS credit gap and real house price growth, which
     MSV's baseline does not have. House prices absorb part of the boom: our house price
     coefficient on unemployment is negative at h = 4–8.
  4. *Inference.* We use Driscoll-Kraay (Bartlett kernel, bandwidth h + 1). MSV cluster by
     country. Clustering handles within-country serial correlation from overlapping horizons
     but assumes independence across countries. Driscoll-Kraay also allows the common 2008-type
     shocks, so it is the more conservative choice for a panel without year effects. See
     `driscoll-kraay-1998.md`.
  5. *Sample.* Our quarterly panel starts with the BIS/OECD quarterly series, so it has far fewer
     pre-1990 busts than MSV. That is why `jst_lp` is the better check on magnitudes.
- **Gotcha:** MSV's Δ3 debt-to-GDP ratio moves with the GDP denominator. Their col. 9 check
  (scaling by GDP at t−4) is a cheap robustness test we do not yet run.

## Relevance to credit / rates

For a credit desk, this paper turns "leverage build-up" into numbers: about 2 pp of lost GDP and
+0.8 pp unemployment over three years per one-SD household debt boom. Those are the
macro inputs to consumer-ABS, bank and cyclical-credit loss scenarios. MSV also find that IMF and
OECD forecasts miss this (Table 6), so consensus growth forecasts run too high after household
booms. Our LP pressure score (`pressure()`) and the country paths (`country_forecasts()`) put
this fact to work across countries.

---

## Plain-English filing

**Core assumptions (in words).** When households pile on debt quickly, over about three years,
it does not signal confidence about future incomes. Instead it borrows growth from the future,
and the bill comes due as weaker spending, higher unemployment and slower GDP. The paper
measures this as a forecasting relationship and does not claim the debt itself causes the bust.

**Core modeling technique (in words).** For each country-year, take the change in household debt
to GDP over the last three years (stopping a year before today). Regress GDP growth (or the
change in unemployment) over the next h years on it, with country fixed effects and lagged
growth. Then repeat for each h to trace out the path (Jordà local projections).

**How to read the output.** A positive coefficient on unemployment means a household-debt boom
today predicts more slack in about three years. In our implementation, read our +1.0 pp
(quarterly, 12 quarters) or +0.36 pp (JST, 5 years) as "one SD of household build-up ⇒ this
much extra unemployment later." It is a scenario translation, not a point forecast.
