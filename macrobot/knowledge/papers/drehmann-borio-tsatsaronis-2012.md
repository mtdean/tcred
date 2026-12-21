# Characterising the financial cycle: don't lose sight of the medium term! (Drehmann, Borio & Tsatsaronis, 2012)

**Citation:** Drehmann, M., Borio, C., & Tsatsaronis, K. (2012). "Characterising the financial cycle: don't lose sight of the medium term!" BIS Working Paper No 380, June 2012. This paper was prepared for the Federal Reserve Bank of Chicago–ECB 14th Annual International Banking Conference, November 2011.
**Link:** https://www.bis.org/publ/work380.htm · **text read (all quotes below):** https://www.bis.org/publications/working-paper-380-characterising-financial-cycle-dont-lose-sight-medium-term.pdf
**Family:** credit
**Status:** summarized → build target: a medium-term financial-cycle module. It does not exist yet. The financial-cycle signal is used informally in `models/credit/global_credit_cycle.py` (household leverage + housing groups)

> **Source note.** Every quote is copied from the BIS WP 380 PDF (June 2012) linked above,
> retrieved 2026-12-20. Page numbers are the printed WP numbers. The abstract is on p. iii.
> Arabic page n is PDF page n + 6.

## One-line contribution

The paper defines the financial cycle empirically as the medium-term (8-30 year) co-movement of
credit, credit-to-GDP and residential property prices, not equity prices: "We identify the
financial cycle with the medium-term component in the joint fluctuations of credit and property
prices; equity prices do not fit this picture well." (Abstract, p. iii). The cycle's peaks line
up with domestic banking crises. It averages about 16 years, and it has lengthened since
financial liberalisation in the mid-1980s.

## Model

Two descriptive methods are applied to each series and then combined. There is no estimated
model.

**1. Frequency-based filter (§1.2, p. 4).**
- The bands: "Similarly to their work, we employ a band-pass filter to isolate short-term
  cycles, with a duration between 5 and 32 quarters (the typical business-cycle length), and
  medium-term cycles, with a duration between 8 and 30 years (or 32 and 120 quarters)."
- The filter: "We use the band-pass filter suggested by Christiano and Fitzgerald (2003) to
  isolate the component of each series that corresponds to the chosen frequency interval."
- What is filtered: "Like Comin and Gertler (2006), we filter the data in annual growth rates
  (ie four-quarter differences in log-levels)." The output is then turned back into levels: "To
  facilitate comparison with the turning-point analysis, we then convert the resulting series
  into log-levels by cumulating growth rates from zero, starting at the beginning of the
  observation period."
- Why 30 years is the upper bound (footnote 8, p. 4): "Given that some series start after 1960
  and a few as late as 1970, we examine cycles that are up to 30 years long."
- **Composite.** "For cycles derived from the frequency-based filters, we aggregate by taking
  the average of the filtered series, since the components are continuous series of comparable
  units of measurement." (§3.1, p. 13)

**2. Turning-point analysis (§1.3, p. 5; Annex, pp. 27–28).** This is Bry-Boschan as adapted to
quarterly data by Harding-Pagan (2002).
- **Short-term (ST) algorithm.** "We define local maxima (minima) at time t if the value of the
  series is the highest (lowest) within the five-quarter window centred at t." The minimum cycle
  is 5 quarters and the minimum phase 2 quarters.
- **Medium-term (MT) algorithm.** "This determines local maxima and minima over a nine-quarter
  window, and sets the minimum cycle length equal to 5 years (40 quarters)." The minimum phase
  is 2 quarters, and the paper says this rule is never binding.
- **Both algorithms.** Peaks and troughs must alternate. A trough (peak) must be lower (higher)
  than the preceding peak (trough).
- **Composite turning points (Harding-Pagan 2006, modified).**
  1. For each series and quarter, compute the distance in quarters to the nearest own peak or
     trough.
  2. Take the median across series.
  3. Candidate turning points are local minima of that median distance.
  - **Acceptance rule.** "We identify a regular turning point in the common cycle if
    peaks/troughs of the individual series are within 6 quarters on either side of the turning
    points in the combined cycle (ie we adopt a window of 3 years)." (§3.2, p. 14). A
    **weak** turning point is one where the series are more than 6 and up to 12 quarters away.
  - **Departure from Harding-Pagan.** Unlike them, the authors require *all* component series
    to have a turning point inside the cluster.
- **Series that make up the cycle.** "On the basis of these findings and the messages from the
  analysis in the previous section we construct the financial cycle from three variables:
  residential property prices, real credit and the credit-to-GDP ratio." (§3.2, p. 14)

## Key assumptions

- **Medium term, not business-cycle frequencies.** "We compare short-term cycles, which last
  between 1 to 8 years and correspond to traditional business cycle frequencies, with
  medium-term cycles, lasting between 8 and 30 years." (Introduction, pp. 1–2)
- **Units.** "All series are in real terms (deflated by CPI) and in logs. The only exception is
  the credit-to-GDP ratio, which is expressed in percentage points. All series are normalised by
  their respective value in 1985Q1 to ensure comparability of the units." (§1.1, p. 3)
- **Equity is excluded on evidence, not by assumption.**
  - Phase alignment: "The phases in the credit and property price cycles are well aligned
    (concordance around 70%)." (§3.2, p. 14). Equity's concordance with the others is 53-59%.
  - Correlation: "The cross-country average contemporaneous correlation between the
    medium-term components of the house price and credit series is 60% and between house prices
    and the credit-to-GDP ratio 42%." Equity correlates 37% with credit, 15% with credit-to-GDP
    and 12% with house prices.
- **The MT minimum cycle is deliberately short.** The paper uses 5 years, below the 8-year
  band-pass floor, because 5 years is the minimum distance between two crises in a country in a
  broader sample. The paper notes this biases the algorithm towards finding shorter cycles.
- **Regime dependence.** This is the authors' interpretation. Liberalisation from the mid-1980s
  and credible anti-inflation regimes lengthened and amplified the cycle (§5, p. 21).

## Data

- **Sample.** Seven countries: Australia, Germany, Japan, Norway, Sweden, the United Kingdom
  and the United States. "Our analysis covers seven countries and the period 1960-2011."
  (p. 2). The data are quarterly.
- **Series.** Five financial variables plus GDP:
  - credit to the private non-financial sector
  - credit-to-GDP
  - equity prices
  - residential property prices
  - an aggregate asset price index that combines residential property, commercial property and
    equity prices
- **Credit coverage.** Total credit is used for the US only (footnote 6, p. 3): "For all other
  countries, we are constrained to using bank credit."
- **Coverage requirement.** Every variable must be available for at least 40 years in all
  countries. That rules out spreads, NPLs, leverage and default rates.
- **Crises.** "The period of our analysis includes eleven systemic banking crises (henceforth
  referred to also as “financial crises”)." (p. 4). The dates follow Laeven-Valencia (2008,
  2010) and Reinhart-Rogoff (2008), with adjustments from central banks.

## Results to reproduce

**How the financial cycle is measured, in numbers**
- **Medium-term components dominate.** "In all cases the volatility of the medium-term cyclical
  component exceeds that of the shorter-term one." (§2.1, p. 6). Table 1 gives the ratio of
  medium-term to short-term std:

  | Series | Ratio range |
  |---|---|
  | Credit | 1.80 (DE) to 6.78 (SE); US 3.87 |
  | Credit/GDP | 2.83 (DE) to 7.36 (AU); US 4.92 |
  | House prices | 1.75 (AU) to 4.91 (SE); US 3.91 |
  | Equity | 1.30 to 2.14 |
  | GDP | 1.51 (US) to 3.25 (AU) |

- **Individual-series cycle lengths (turning points, medians).** "Medium-term cycles last
  between 8 to 18 years, with their length varying across variables (last column, upper panel,
  Table 3)." (p. 8). "Credit has the longest medium-term cycle (18 years), and equity prices the
  shortest (9 years)." Table 3 gives the medium-term peak-to-peak durations in quarters:

  | Credit | Credit/GDP | House prices | Equity | AAP | GDP |
  |---|---|---|---|---|---|
  | 72 | 41 | 42 | 38 | 37 | 44 |

  Short-term cycles are 11-22 quarters.
- **Lengthening after 1985 (Table 4).** "The length of credit cycles increases by a factor close
  to four, from around 5 to nearly 19 years." (p. 9). House-price cycles go from 6 to 14 years.
  The trough-to-peak amplitude goes from 36% to 94%.
- **Financial cycle length.** "Over the whole sample, the duration of the financial cycle is, on
  average, around 16 years (64 quarters)." (§3.3, p. 18). From the introduction: "But when
  considering only cycles that peaked after 1998, the average duration is nearly 20 years,
  compared with 11 for previous ones." (p. 2). Table 8 gives 64 quarters for all cycles, 50 for
  peaks before 1998 and 78 for peaks after 1998.
- **Versus the business cycle.** "The standard business-cycle length is between 6 quarters to 8
  years;" and "the financial cycle lasts between 10 and 20 years, depending on whether the
  economy was liberalised or not." (§4, p. 19). Further: "On average, the standard deviation of
  the frequency-based financial cycle is more than seven times larger than that for the cycle in
  output at business cycle frequencies." And: "By contrast, the financial cycle contracts for
  more than 3 years on average." (p. 19)

**Crises and peaks**
- **Domestic crises.** "More specifically, all the financial crises with domestic origin (ie,
  those not arising from losses on cross-border exposures) occur at, or close to, the peak of
  the financial cycle." (p. 2). The sample has 10 domestic crises; Germany 2007 is the
  cross-border case.
- **Distance from peak to crisis (Table 5, averages excluding DE, in quarters).**

  | Method | Credit | Credit/GDP | House prices | Equity | AAP | GDP |
  |---|---|---|---|---|---|---|
  | Band-pass | −1 | +1 | −2 | −11 | −11 | −8 |
  | Turning point | +1.7 | +2.6 | −4.4 | −8.0 | −4.9 | −0.1 |

  Negative means the peak comes before the crisis.
- **Agreement between methods.** "No fewer than 17 out of 23 peaks are identified by both
  methods." (p. 17)
- **Peaks close to crises (Table 6, medium-term, within ±12 quarters).** Counts are peaks close
  to a crisis / peaks not close.
  - Credit: 10/11 (48%); post-1985 9/5 (64%)
  - Credit/GDP: 10/21 (32%); post-1985 9/9 (50%)
  - House prices: 10/15 (40%); post-1985 9/4 (69%)
  - Equity: 8/29 (22%)
  - The paper also says all ten domestic-origin crises occurred near a peak in the credit and
    house-price cycles.
  - Post-1985, credit and property prices: "Here, around 65-70% of cyclical peaks in credit and
    property prices occur close to crises." (p. 13)
  - Short-term cycles: "Only 20-30% of identified peaks are close to a crisis." (p. 13)
- **Crisis cycles are bigger.** "For example, the credit cycle associated with crises is on
  average four years longer (15 instead of 11 years) and its trough-to-peak amplitude is almost
  200%, compared with 120% for other cycles." (p. 13)

**Recessions (Table 9, p. 20)**
- "We find that recessions are deeper when they coincide with the contraction phase of the
  financial cycle. And the magnitudes are substantial: on average real GDP drops by around 50%
  more (-3.4% versus -2.2%)."
- Post-1985 the contrast is −1.8% vs −3.6%.
- Without a crisis: "Even when no banking crisis takes place, recessions are deeper than in the
  expansionary phases of the financial cycle (-3% versus -2.2%)."

**Reproduction targets for macrobot.** All tests are offline, on a US extract unless stated.

1. **Synthetic test.** Simulate a log series that is the sum of a 16-year sine, a 4-year sine
   and noise. The CF band-pass (32-120q on 4-quarter differences, then cumulated) must recover
   the 16-year component with correlation > 0.9. The MT turning-point algorithm must find peaks
   about 64 quarters apart, ±4.
2. **US on real data.** The composite of real credit, credit/GDP and real house prices should
   have MT turning-point peaks within ±6 quarters of 2007Q3 and 1990Q3 (Table 8: US 2007Q3 and
   US 1990Q3 are both-method, crisis-coincident peaks). The ratio of medium-term to short-term
   std should be > 2 for credit and credit/GDP (paper: 3.87 / 4.92).
3. **Cross-country, using our crisis events.** At least 80% of domestic-origin crises since 1985
   should lie within ±12 quarters of a composite peak (paper: 10/10). Mean composite cycle
   length should be 60-80 quarters on post-1985 data (paper: 78 for post-1998 peaks).

## Reproduction notes

- **What exists today.** Nothing in macrobot implements the DBT filters. A search of `src/`,
  `scripts/` and `tests/` on 2026-12-20 found no band-pass (CF/BK) or Harding-Pagan
  turning-point code.
  `global_credit_cycle.py` takes the paper's *variable choice* but not its *frequency*:
  - **Leverage group:** 12-quarter change in credit/GDP plus the BIS credit gap.
  - **Housing group:** real house prices, % y/y.
  - **No equity prices.** This matches DBT's exclusion of equity.

  The 12-quarter change and the y/y transforms sit at business-cycle frequency. The only
  medium-term filter in the stack is the BIS gap, a one-sided HP with λ = 400,000. Drehmann &
  Juselius (2013, WP 421, p. 13) explain that choice as "implying that financial cycles are four
  times longer than standard business cycles"; see `drehmann-juselius-2014.md`.
- **A consistency check on our numbers.** `z_hpi_real_yoy_hh` has AUC **0.404** for crises 1-4
  quarters ahead and **0.546** at 5-12 quarters (`docs/international_validation.md`). That fits
  DBT's finding that house prices peak before the crisis: −4.4 quarters on average by turning
  points, −2 by band-pass. By the last year, y/y house-price growth is already falling. Credit
  and credit/GDP peak at or just after the crisis. That fits our credit-to-GDP features keeping
  their AUC in the 1-4 quarter window: `f_credit_gdp_hh` 0.716, `f_credit_gap_any` 0.710.
- **Implementation sketch for a future `financial_cycle.py`.**
  1. **Band-pass.** Use `statsmodels.tsa.filters.cf_filter.cffilter(x, low=32, high=120,
     drift=False)` on `100·Δ₄ log` series, then cumulate. statsmodels ≥ 0.14 is already a
     dependency. The CF filter is asymmetric and full-sample, so the end-of-sample estimate is
     revised. Report it as descriptive, not real-time.
  2. **Turning points.** Write Harding-Pagan with a 9-quarter window, 40-quarter minimum cycle
     and 2-quarter minimum phase. Add the alternation rule and the paper's
     trough-below-preceding-peak rule. Combine with the median-distance cluster rule (6 / 12
     quarters).
  3. **Inputs.**
     - `BIS_CREDIT_GDP_PNFS` (pp)
     - real credit = `BIS_CREDIT_XDC_PNFS` deflated by CPI. This needs a quarterly CPI in the
       panel; check coverage first.
     - `BIS_HPI_REAL` (index, logs)

     Normalise to 1985Q1. JST annual `real_loans` and `hpi_real` give a long-history
     cross-check.
  4. **Paper vs our data.** DBT used bank credit outside the US. We have BIS total credit, so
     results can differ for countries with large non-bank credit.
- **Gotcha.** A 120-quarter upper band on a series starting in 1990 leaves about 140 quarters,
  barely one cycle. Medium-term components for most of our post-1990 panel will be weakly
  identified. Run the method on BIS series back to the 1960s-70s where available, and on JST
  for the 18 long-history economies.

## Relevance to credit / rates

The paper gives the medium-term clock behind every credit-desk late-cycle call. Peaks in the
joint credit and property cycle are where domestic banking crises happen. Recessions that land
in the cycle's contraction phase cost about 50% more output. That is the difference between a
spread-widening episode and a default cycle.

The policy point applies to our models too. Equity prices and short-run growth are the wrong
gauges. The authors' "unfinished recession" argument: "Policy responses that fail to take
(medium-term) financial cycles into account can help contain recessions in the short run but at
the expense of larger recessions down the road." (Conclusion, p. 23). For our household cycle,
leverage and housing should be read at multi-year horizons, and a bounce in equity or GDP should
not by itself move a country out of late-cycle.

### Quote bank (for docstrings; all from the WP 380 PDF above)

- "We identify the financial cycle with the medium-term component in the joint fluctuations of
  credit and property prices; equity prices do not fit this picture well." (Abstract, p. iii)
- "Third, those cycles are best captured by combinations of credit and property prices; equity
  prices do not fit the picture well." (Conclusion, p. 23)
- "Over the whole sample, the duration of the financial cycle is, on average, around 16 years
  (64 quarters)." (§3.3, p. 18)

---

## Plain-English filing

**Core assumptions (in words).** Credit and house prices move in long, slow waves of about 16
years, well beyond the 2-8 year business cycle. The long wave matters because crises happen at
its tops. Stock prices are too jumpy and out of sync with credit to belong in it. The waves got
longer and bigger once finance was deregulated and central banks stopped having to fight
inflation every few years.

**Core modeling technique (in words).** There are two independent ways to find the wave, and
they agree:
1. Strip each series down to its 8-30 year fluctuations with a frequency filter and average
   credit, credit/GDP and house prices.
2. Date the peaks and troughs directly. A peak is the highest point in a 9-quarter window, a full
   cycle is at least 5 years, and a common peak is one where all three series peak within about
   1.5 years of each other.

**How to read the output.** If a country's composite credit-and-housing cycle is near a peak, a
banking crisis is historically likely within about 3 years. All 10 home-grown crises in the
sample were at such peaks. If the cycle has turned down, expect a multi-year contraction, and
expect any recession in that window to be about half again as deep. A recovering stock market or
GDP during a credit-and-housing upswing is not reassurance. The paper calls the 1987 and 2001
episodes unfinished recessions.
