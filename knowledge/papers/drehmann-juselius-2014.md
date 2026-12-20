# Evaluating early warning indicators of banking crises: Satisfying policy requirements (Drehmann & Juselius, 2014)

**Citation:** Drehmann, M., & Juselius, M. (2014). "Evaluating early warning indicators of banking crises: Satisfying policy requirements." *International Journal of Forecasting*, 30(3), 759–780. Working-paper version: BIS Working Paper No 421, August 2013.
**Link:** https://doi.org/10.1016/j.ijforecast.2013.10.002 · WP landing page: https://www.bis.org/publ/work421.htm · **text read (all quotes below):** https://www.bis.org/publications/working-paper-421-evaluating-early-warning-indicators-banking-crises-satisfying-policy-requirements.pdf
**Family:** credit
**Status:** summarized → stylised facts partly reproduced in `models/credit/credit_cycle_validation.py` (`early_warning()`), not their table values

> **Source note.** Every quote is copied from the BIS WP 421 PDF (August 2013) linked above,
> retrieved 2026-12-20. Page numbers are the printed WP page numbers (PDF page = printed + 2).
> The IJF article is the refereed version. Its wording and numbers may differ slightly; we did
> not read it. The math symbols in Criteria 1-3 are in an embedded Symbol font that plain text
> extraction drops. We decoded them from the font's glyph IDs (`>`, `≤`, `∈`, `−`, `+`), so the
> criteria are written below as our transcription, not as quotes.

## One-line contribution

Built early-warning evaluation around what a macroprudential policymaker needs. AUC is the
metric because the costs and benefits of acting are unknown, and the evaluation adds explicit
requirements on how early and how stable a signal is. On those terms the **credit-to-GDP gap**
(long horizons) and the **debt service ratio** (short horizons) beat every other indicator:
"Applying the criteria to a set of potential EWIs, we find that the credit-to-GDP gap and a new
indicator, the debt service ratio (DSR), consistently outperform other measures. The
credit-to-GDP gap is the best indicator at longer horizons, whereas the DSR dominates at shorter
horizons." (Abstract, p. 1)

## Model

There is no estimated model. The method is **non-parametric ROC/AUC evaluation of single
indicators, one horizon at a time**.

- **Signal and threshold.** The paper frames each indicator S as a threshold rule, with
  TPR_S(θ) = P(S > θ | B = 1) and FPR_S(θ) = P(S > θ | B = 0) (§2.1, p. 6). The ROC curve maps
  FPR to TPR over all θ, and AUC = ∫₀¹ ROC(FPR) dFPR (p. 7). AUC is 0.5 for an uninformative
  indicator.
- **Why AUC.** The paper says the costs and benefits of policy are unknowable: "A possible
  solution is to look at the entire ROC curve, which essentially amounts to evaluating the
  signal over the full range of possible utility functions (Elliot and Lieli (2013))." (§2.1,
  p. 7)
- **Horizon-specific AUC.** Each horizon h = −20 … −1 quarters gets its own AUC: "When we
  compute AUC(Si,h), we ignore signals in all other quarters than h in the window." The negatives
  for every h come from outside the window: "The FPR(S i,-6), on the other hand, is based on all
  signals issued outside the five year window before crises." (§2.2, p. 9)
- **Estimation.** "We use trapezoid approximations to smooth the estimated curves when
  calculating the AUC values." (§4, p. 16). Standard errors are clustered by country, with
  "standard errors via bootstraps using 1,000 replications." (p. 17)

### Policy-requirement criteria (§2.2–2.3)

The paper assumes indicators rise as a crisis approaches. Criteria 1-3 below are our
transcription of the equations on pp. 9-10.

- **Timing window.** "We therefore require that signals should arrive at least one and a half
  years but no more than five years ahead of a crisis." (§1, pp. 3–4). The lower bound: "This
  suggests that EWIs should start issuing signals at least 6 quarters before a crisis." The
  upper bound: "But to be conservative, we use a 5 year horizon for our empirical analysis."
  (§2.2, p. 8)
- **Criterion 1 (right timing).** AUC(S_{i,h}) > 0.5, statistically, for some horizon
  h ∈ [−20, −6]. If an indicator changes direction across horizons, the paper uses ≠ 0.5
  instead.
- **Criterion 2 (stability).** AUC(S_{i,−6−j}) ≤ AUC(S_{i,−6}) ≤ AUC(S_{i,−6+k}) for
  j = 1,…,14 and k = 1,…,5. This is tested statistically: the Sig −6 row of Table A2. The
  rationale: "To judge the stability of an indicator Si, we therefore assess whether the
  signalling quality of Si is deteriorating when the forecast horizon becomes shorter." Also:
  "By definition, any informative signal that reverses direction during the policy relevant
  horizons is deemed not stable." (p. 9)
- **Criterion 3 (ranking).** S_i outperforms S_j at horizon h if AUC(S_{i,h}) > AUC(S_{j,h})
  (p. 10). The Sig top row of Table A2 tests the difference from the best indicator.
- **Untested requirements (§2.3).** The paper also asks for **robustness** across samples and
  crisis dating, and for **interpretability**: an EWI "needs to “make sense”" (p. 10).

## Key assumptions

- **Real time.** All gaps and averages are one-sided. "We derive gap measures by subtracting a
  one-sided Hodrick-Prescott filtered trend from the level of a series." "To ensure that trends
  are stable enough, we require at least 10 years of information." (§3.2, p. 13)
- **Financial-cycle smoothing.** "We set lambda for all the gaps to 400,000, implying that
  financial cycles are four times longer than standard business cycles." (p. 13). This is the
  Basel III countercyclical-buffer convention.
- **DSR as a deviation, not a level.** "To account for this, we subtract 15-year rolling
  averages from the DSRs for our analysis." (p. 13)
- **What the DSR measures.** "The DSR is a measure of the proportion of interest payments and
  mandatory repayments of principals relative to income for the private non-financial sector as
  a whole and can be interpreted as capturing incipient liquidity constraints of private sector
  borrowers." (§3.1, p. 11). Why it differs from the gap: "If both lending rates and maturities
  are constant, the DSR and the credit-to-GDP gap provide the same information." (p. 11)
- **Mechanism for the different timing:** "As the credit-to-GDP gap reflects the build-up of
  leverage of private sector borrowers and the DSR captures incipient liquidity constraints,
  their timing is somewhat different." (§1, p. 4)
- **Post-crisis rows are dropped.** "We also drop the crisis quarter and two years afterwards,
  as binary EWIs become biased if the post-crisis period is included in the analysis (Bussiere
  and Fratzscher (2006))." (§3.2, p. 12)
- **Non-parametric on purpose.** Indicators are highly persistent (Table 1: AR sums of 0.95 for
  the gap and 0.97 for the DSR), and fitted logit values would leak full-sample information. So
  the paper evaluates raw indicators, not regression scores (§3.3, pp. 14-16).

## Data

- **Panel.** "We analyse quarterly time-series data from 26 countries. The sample starts in 1980
  for most countries, and at the earliest available date for the rest. It ends in 2012 Q2."
  (§3.2, p. 12)
- **Size.** The balanced baseline sample has "around 2,500 quarterly observations and 19
  systemic crises" (p. 12). The robustness checks use up to 31 crises and about 3,300
  observations.
- **Crisis dates.** "With respect to the dating of systemic banking crises we follow Laeven and
  Valencia (2012), but ignore three crises that were primarily driven by cross-border
  exposures." (p. 12). Those three are Germany, Sweden and Switzerland in 2007-08, plus a few
  date adjustments agreed with central banks.
- **Credit.** Total credit to the private non-financial sector from the BIS database
  (Dembiermont et al 2013); New Zealand uses bank credit. DSRs come from Drehmann & Juselius
  (2012, BIS QR).
- **Ten indicators.**
  - credit-to-GDP gap
  - real credit growth
  - DSR
  - property price gap and growth
  - equity price gap and growth
  - real GDP growth
  - non-core liability ratio (Hahm-Shin-Shin)
  - History (count of past crises)

## Results to reproduce

**Headline AUCs, baseline balanced sample (Table A2, pp. 31–32).** h is quarters before the
crisis.

| h | −1 | −2 | −3 | −4 | −5 | −6 | −7 | −8 | −9 | −10 | −11 | −12 | −13 | −14 | −15 | −16 | −17 | −18 | −19 | −20 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Credit-to-GDP gap | 0.83 | 0.84 | 0.84 | 0.85 | 0.85 | 0.85 | 0.85 | 0.85 | 0.85 | 0.86 | 0.85 | 0.84 | 0.83 | 0.83 | 0.82 | 0.83 | 0.82 | 0.81 | 0.80 | 0.80 |
| DSR | 0.94 | 0.94 | 0.94 | 0.93 | 0.92 | 0.91 | 0.89 | 0.86 | 0.85 | 0.82 | 0.80 | 0.76 | 0.74 | 0.72 | 0.69 | 0.68 | 0.67 | 0.66 | 0.64 | 0.62 |
| Credit growth | 0.52 | 0.57 | 0.63 | 0.66 | 0.70 | 0.71 | 0.73 | 0.75 | 0.76 | 0.75 | 0.77 | 0.73 | 0.71 | 0.72 | 0.70 | 0.70 | 0.70 | 0.68 | 0.67 | 0.69 |
| Property price gap | 0.54 | 0.57 | 0.62 | 0.67 | 0.71 | 0.73 | 0.76 | 0.78 | 0.78 | 0.77 | 0.77 | 0.76 | 0.75 | 0.72 | 0.69 | 0.67 | 0.67 | 0.65 | 0.64 | 0.63 |
| Property price growth | 0.28 | 0.32 | 0.35 | 0.40 | 0.49 | 0.55 | 0.64 | 0.73 | 0.75 | 0.77 | 0.80 | 0.78 | 0.77 | 0.77 | 0.72 | 0.72 | 0.71 | 0.67 | 0.68 | 0.65 |

- **95% bands.** Credit gap: 0.75–0.92 at h = −1 and 0.73–0.87 at h = −20. DSR: 0.91–0.98 at
  h = −1 and 0.52–0.72 at h = −20. Bootstrap standard errors are about 0.04 for the gap and
  0.02–0.06 for the DSR.
- **Which wins where.** Table A2 note: "Highest AUC for horizon -1 to -10 is DSR and from -11 to
  -20 the credit-to-GDP gap." (p. 32)
- **Text versions of the same facts (§4.1, p. 17).**
  - DSR: "In the last four quarters before crises, the DSR is even a nearly perfect indicator:
    its AUCs are around 0.94% with the upper confidence intervals close to 100% (see Table A2,
    Annex 2)." The `0.94%` is the paper's typo for 0.94.
  - DSR at policy horizons: "But AUCs for horizons -6 to -10 are still impressive with values
    between 0.82 and 0.91."
  - Credit gap: "The credit-to-GDP gap shows a markedly different pattern. Its AUCs are highly
    stable. In the first four years, they fluctuate between 0.83 and 0.85. Only in the last four
    quarters (ie quarter -16 to -20) do AUCs start to drop to 0.8."
- **Which indicators pass the criteria.** The credit gap, the DSR and non-core liabilities pass
  Criteria 1 and 2. Non-core liabilities are always significantly below the best indicator.
  Property-price variables and credit growth fail stability, because their AUC falls in the
  run-up to a crisis. Property price growth reverses sign about one year before the crisis.
- **Robustness.**
  - Sub-periods (§4.2.1, p. 20): "The signalling qualities of the credit-to-GDP gap and credit
    growth are somewhat reduced in the more recent sample." This is because of long credit booms
    in Ireland, Spain and Portugal.
  - G20 sub-sample (§4.2.2, p. 20): "In the G20 subsample, the AUC for the credit-to-GDP gap is
    close to or above 0.9 from horizon -16 onwards."
  - Non-G20 sub-sample: "For the non-G20 countries, however, the AUC of the DSR is extremely
    high: From horizon -6 onwards even the lower confidence band is at a minimum 0.94 and the
    upper one is always 1."
  - Wider crisis set including cross-border crises (§4.2.3, p. 24): the DSR AUCs "are still well
    above 0.8 from horizon -7 onwards, peaking at 0.89 one quarter before the crisis."
- **Combining indicators (§4.3, p. 26).** The paper combines indicators with a min{} rule. The
  only material gain: "The only real exception to this pattern results from combining the DSR
  and the credit-to-GDP gap, in which case their complementing time profiles can be exploited."
- **Real-time vs two-sided filtering (Annex 1, p. 27).** Two-sided gaps: "The gaps become more
  informative at shorter and less informative at longer horizons."

**Our targets** (macrobot, `docs/international_validation.md`, generated 2026-12-20). These are
stylised targets because our design differs; see the notes below.

| Our feature | Ours, crisis 1-4q | Ours, crisis 5-12q | DJ comparable | Target / tolerance | Status |
|---|---|---|---|---|---|
| `z_dsr_hh` (household DSR, expanding z) | **0.857** (n 1,037, 52 crises) | 0.711 | DSR h −1…−4: 0.93–0.94; h −5…−12: 0.76–0.92 | ≥ 0.70 at 1-4q (docstring target) | met |
| `z_dsr_pnfs` (private non-fin. DSR, the DJ concept) | 0.701 (n 1,938, 64) | 0.534 | as above | ≥ 0.70 at 1-4q | borderline |
| `z_dsr_nfc` | 0.511 | 0.465 | (DJ do not split) | none | — |
| `f_credit_gap_any` (raw BIS gap, lagged 1q) | **0.710** (n 3,756, 150) | **0.657** (n 3,456, 248) | gap h −1…−4: 0.83–0.85; h −5…−12: 0.84–0.86 | > 0.60 at both horizons | met |
| `z_credit_gap_any` | 0.625 | 0.640 | DJ use the raw gap | none | z-scoring loses signal |
| `z_hpi_real_yoy_hh` | 0.404 | 0.546 | property price growth: 0.28–0.40 at h −1…−4, 0.49–0.78 at h −5…−12 | below 0.5 at 1-4q, above 0.5 at 5-12q | sign pattern reproduced |

- **The facts we reproduce.**
  - The DSR, as a deviation from its own mean, is the best short-horizon signal, and much
    weaker at 5-12 quarters.
  - The raw gap is informative at both horizons, and flatter across horizons than the DSR.
  - Property price growth inverts just before crises.
- **The DJ fact we do not reproduce.** Our gap does not beat the DSR at 5-12 quarters:
  0.657 vs 0.711 for `z_dsr_hh`.
- **Level gap to DJ.** Our levels sit about 0.10–0.15 below theirs. A shortfall of up to about
  0.10 on the gap and the DSR is inside what the design differences below can explain. More
  than that would point to a data problem.

## Reproduction notes

- **Module.** `src/macrobot/models/credit/credit_cycle_validation.py`. `early_warning()`
  computes Mann-Whitney AUCs, which equal the trapezoid AUC, for each `EW_FEATURES` column
  against `y_crisis_1_4` and `y_crisis_5_12`. Features and targets come from
  `data/intl/modeling.py`: lagged one quarter, expanding z-scores with at least 20 quarters, and
  crises from JST, ESRB and Laeven-Valencia 2026 with COVID excluded. The report is written by
  `scripts/validate_intl.py` to `docs/international_validation.md`.
- **Design differences from DJ.** Each one moves our AUCs, so they are not comparable
  cell-for-cell.
  1. **Pooled horizons instead of per-h AUCs.** We pool 1-4q and 5-12q windows instead of one AUC
     per h ∈ [−20, −1].
  2. **Different negatives.** DJ's negatives are all quarters *outside the 20-quarter pre-crisis
     window*. Ours: for `y_crisis_1_4`, quarters 5-12 before a crisis count as negatives. Those
     are high-gap quarters, which depresses the gap's 1-4q AUC. For `y_crisis_5_12`, quarters 1-4
     before a crisis count as negatives, which depresses the DSR's 5-12q AUC. To match DJ, set
     to NaN every quarter 1-20 before a crisis that is not in the target window.
  3. **Post-crisis exclusion.** DJ drop the crisis quarter plus 8 quarters. `crisis_indicator()`
     sets NaN from the start to the end of the crisis, or start + 8 quarters if no end date.
     This is similar but not identical.
  4. **DSR transform.** DJ subtract a 15-year rolling mean. We use an expanding-window z-score
     (deviation from the own mean, scaled). DJ use the PNFS DSR; our best DSR is the household
     one.
  5. **Gap.** We use the BIS-published credit gap. DJ build a one-sided HP gap with
     λ = 400,000 on BIS total credit, the same convention. Ours is lagged a further quarter for
     publication.
  6. **Sample.** Ours is post-1990, with more countries and many 2007-08 euro-area crises.
     Several of those crises were imported. DJ drop cross-border-driven crises; we keep them.
     DJ's own robustness section warns about this: "For example, we should not expect the Swiss
     credit-to-GDP gap – an indicator of domestic financial vulnerabilities – to predict the near
     failure of one systemically relevant bank in Switzerland due to the bank’s business in the
     United States." (p. 24)
- **To implement next.**
  - Per-horizon AUCs h = −20…−1 with DJ-style negatives.
  - Country-clustered bootstrap SEs with 1,000 draws.
  - The Criterion 2 check against AUC at h = −6.
  - A `dsr_dev15` feature: DSR minus its 15-year rolling mean.

  Then report the gap and DSR curves next to Table A2.
- **Docstring corrections.** The `credit_cycle_validation.py` docstring says the gap is best
  "2-5 years ahead and the debt service ratio 1-2 years ahead". The `global_credit_cycle.py`
  docstring says the gap is better "3-5 years ahead". Per Table A2 the crossover is between
  h = −10 and h = −11: DSR best at 1-10 quarters, gap best at 11-20 quarters. The paper's own
  wording is in the quote bank below.

## Relevance to credit / rates

The paper explains why our household cycle reads both leverage, through the gap, and burden,
through the DSR. They answer different questions:
- The gap says a boom is building, years out.
- The DSR says borrowers' cash flow is binding now, which comes 1-2 years before the bust.

For a credit desk the DSR leg matters most. It is the transmission channel from policy rates
into household and corporate cash flow, so a rate-hiking cycle shows up in DSR deviations before
it shows up in defaults. The authors stress stability, so a signal that holds steady matters
more than one-quarter AUC spikes. That is also the right standard for a risk-budget signal.

### Quote bank (for docstrings; all from the WP 421 PDF above)

- "The credit-to-GDP gap is the best indicator at longer horizons, whereas the DSR dominates at
  shorter horizons." (Abstract, p. 1)
- "While the credit-to-GDP gap performs consistently well, even over horizons of up to five
  years ahead of crises, the DSR becomes very precise two years ahead of crises." (§1, p. 4)
- "Highest AUC for horizon -1 to -10 is DSR and from -11 to -20 the credit-to-GDP gap."
  (Table A2 note, p. 32)

---

## Plain-English filing

**Core assumptions (in words).** A regulator does not know how costly it is to act too early or
too late, so an indicator should be judged across every possible trade-off. That is what the
area under the ROC curve does. On top of that, a useful warning must arrive between 1.5 and 5
years ahead, so there is time to act but it is not so early that it is ignored. It must not fade
as the crisis gets closer, and it has to make economic sense.

**Core modeling technique (in words).** There is no regression. For each indicator and each
quarter before a crisis, ask how well the indicator's value separates the pre-crisis quarters
from normal quarters (AUC). Then check three things: whether the separation is better than a
coin flip somewhere in the 6-20 quarter window, whether it holds up as the crisis approaches,
and whether it beats the other indicators at that horizon. Gaps are computed in real time with a
very smooth trend (λ = 400,000).

**How to read the output.** A high credit-to-GDP gap means leverage is running ahead of its
trend. Taken seriously it is a 3-5 year warning, and it is roughly equally informative at every
horizon. A DSR well above its own 15-year norm means borrowers are squeezed now. In this sample
it is close to a perfect 1-year warning (AUC about 0.94). Our panel shows the same ordering with
lower numbers: household DSR deviation AUC 0.86 at 1-4 quarters, raw gap 0.71 at 1-4 quarters
and 0.66 at 5-12 quarters.
