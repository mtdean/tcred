# Macrofinancial History and the New Business Cycle Facts (Jordà, Schularick & Taylor, 2017)

**Citation:** Jordà, Ò., Schularick, M., & Taylor, A. M. (2017). "Macrofinancial History and the New Business Cycle Facts." In M. Eichenbaum & J. A. Parker (eds.), *NBER Macroeconomics Annual 2016*, vol. 31. University of Chicago Press (page range not verified for this note). (Drafts: NBER Working Paper 22743, October 2016; FRBSF Working Paper 2016-23, September 2016.)
**Link:** https://doi.org/10.1086/690241 (DOI and NBER draft date not verified in this session) · NBER WP: https://www.nber.org/papers/w22743 · full text read for this note: https://www.frbsf.org/wp-content/uploads/wp2016-23.pdf · data: https://www.macrohistory.net/database/
**Family:** credit (data source and stylized facts)
**Status:** summarized. The database is implemented in `data/intl/crises.py::JSTSource` (JST R6). The stylized facts are not yet a test target.

> **Source caveat.** NBER refused scripted downloads (HTTP 403), so the quotes come from the
> FRBSF Working Paper 2016-23 version (September 2016, "Paper presented at the NBER
> Macroeconomics Annual Conference 2016"). It is the same paper as NBER WP 22743, but the
> published NBER Macroeconomics Annual chapter may differ in wording and pagination. Page
> numbers are the WP's printed numbers (PDF page = printed + 2). PDF extraction renders the
> author's name as "Jord`a" and keeps the "ﬁ"/"ﬂ" ligature glyphs. Both are reproduced as extracted.

## One-line contribution

Introduces the JST Macrohistory Database (17 advanced economies, annual, from 1870). It
documents the "financial hockey stick": private credit/GDP was roughly flat for a century, then
surged after the 1970s, mostly through household mortgages. It also shows that business-cycle
moments depend on leverage. High-credit economies are a little less volatile, but their growth
is more negatively skewed and they have worse tail events.

> "More ﬁnancialized economies exhibit somewhat less real volatility, but also lower growth, more
> tail risk, as well as tighter real-real and real-ﬁnancial correlations." (Abstract, unnumbered
> p.; https://www.frbsf.org/wp-content/uploads/wp2016-23.pdf)

## Model

This is a data-and-facts paper with no structural model. The tools are:

1. **Turning-point analysis.** Recessions are years of negative real GDP per capita growth, and
   expansions are the rest. Each phase is summarised by its duration (years) and rate (% p.a.),
   following Harding-Pagan's "brevity" and "violence" (p. 19). Expansions are then sorted by
   whether credit growth was above or below the country mean (Tables 5–6).
2. **Unconditional moments by era** (pre/post WW2): correlations of credit and money growth with
   output, consumption, investment and house prices (Table 9).
3. **Moments conditional on leverage.** Mean, s.d., skewness and 10th percentile of
   real-per-capita growth, computed in 10-year rolling windows and binscattered against credit/GDP,
   with country fixed effects and global growth controlled (Figures 7–12).

> "we now adopt a straightforward empirical approach to summarize the data, by looking at the
> correlation (or, graphically, a scatter) of any given macroeconomic statistical moment of
> interest ( ˆm) with the credit-to-GDP ratio ( ¯x)." (p. 32)

## Key assumptions

- **Credit = bank lending to the non-financial private sector.** "Leverage" means credit/GDP:
  > "Focusing on private credit, deﬁned henceforth as bank lending to the non-ﬁnancial private
  > sector, we can see that this variable maintained a relatively stable relationship with GDP
  > and broad money until the 1970s." (p. 6)
  > "Throughout this chapter we use the term “leverage” to denote the ratio of private credit to
  > GDP ." (p. 6)
- **Per-capita real GDP** is used to date cycles, because population growth varies widely across
  eras (p. 19, footnote 1).
- **Descriptive, not causal.** The stated aim is to supply moments for a new generation of
  macro-finance models.

## Data

> "We have compiled, expanded, improved, and updated a long-run macro-ﬁnancial dataset that covers
> 17 advanced economies since 1870 on an annual basis." … "The latest vintage covers 17 countries
> and 25 real and nominal variables." (p. 3)

- **Countries (WP vintage, Table 1, pp. 4–5):** Australia, Belgium, Canada, Switzerland, Germany,
  Denmark, Spain, Finland, France, UK, Italy, Japan, Netherlands, Norway, Portugal, Sweden, USA.
  Most series run to 2013.
- **Variables:** real, nominal and PPP GDP, population, consumption, investment, current account,
  exports, imports, government expenditure and revenue, CPI, narrow and broad money, short and
  long rates, stock prices, exchange rate, public debt, bank lending, mortgage lending, household
  lending, business lending, house prices, and a banking-crisis indicator.
- **Coverage gaps that matter for us.** The household/business split starts late in several
  countries. Reading the Table 1 coverage cells as extracted from the PDF: household and business
  lending run from 1990–2013 for the Netherlands, 1978–2013 for Norway, 1979–2013 for Portugal,
  1950–2013 for Italy, Belgium and Germany, and 1945–2013 for the USA. The UK has 1880–2013.
  House prices start in 1970 in Italy and 1971 in Spain. The banking-crisis column covers
  1870–2013 for every country.
- **Our vintage:** `data/intl/crises.py` loads **JST R6** (`JSTdatasetR6.xlsx`, which also
  includes Ireland): 18 countries, annual, 1870–2020. That is a later release than the one in
  this paper.

## Results to reproduce

Stylized facts (all quotes from https://www.frbsf.org/wp-content/uploads/wp2016-23.pdf):

1. **Financial hockey stick.** Credit/GDP was about 50–60% around 1900 and stable until the
   1970s, then surged:
   > "After an initial period of ﬁnancial deepening in the 19th century, the average level of the
   > credit-to-GDP ratio in advanced economies reached about 50%–60% around 1900. With the
   > exception of the deep contraction in bank lending that was seen from the crisis of the Great
   > Depression to WW 2, the ratio was stable in this range until the 1970s." (p. 6)
2. **The great mortgaging:**
   > "Mortgage lending to households accounts for the lion’s share of the rise in credit to GDP
   > ratios in advanced economies since 1980." (p. 9)
   > "By 2010, mortgage lending represented 70% of GDP , more than three times the historical level
   > at the beginning of the 20th century." (p. 9)
3. **Longer expansions after WW2:**
   > "Output expansions have almost tripled after WW2, from 3.1 to 8.6 years, whereas credit
   > expansions have roughly doubled, from 4.2 to 8.3 years." (p. 19)
   Expansion growth fell from 4.1 to 3.0% p.a. The rate of decline in recessions roughly halved,
   from 2.9% to 1.7% p.a. (p. 19).
4. **Credit-intensive expansions are followed by deeper recessions** (Table 5, p. 23). This
   confirms JST 2013:
   > "Consistent with the results reported in our previous work (Jord`a, Schularick, and Taylor
   > 2013), rapid credit growth during the expansion is associated with a deeper recession,
   > especially in the post-WW 2 era. Compare here rates of decline per annum, –1.8% versus –1.6%
   > with the recession lasting about 5 months more." (p. 22)
   Table 5, post-WW2, high vs low credit expansions: expansions last **10.2 vs 7.0 years** and grow
   **3.0 vs 2.7% p.a.** The following recession lasts 1.7 vs 1.3 years at **−1.8 vs −1.6% p.a.**
   Observations: 107 expansions and 108 recessions post-WW2, 271 and 261 in the full sample. The
   paper calls this a net gain: "an additional 12% growth in output relative to a 1% loss during
   the following recession" (p. 22).
5. **Credit and the real economy move together more closely after WW2:**
   > "In the post-WW 2 era, the correlations between credit and real variables have increased
   > substantially, doubling from one period to the other." (p. 30)
6. **Leverage brings less volatility but a fatter left tail (the core result):**
   > "Most importantly, our long-run data provide evidence that high-credit economies may not be
   > especially volatile, but their business cycles tend to be more negatively skewed." (p. 1)
   > "Credit may be associated with a dampening of the volatility of the cycle, but is also
   > associated with more spectacular crashes, and worse tail events." (p. 38)
   > "At a basic level, our core result — that higher leverage goes hand in hand with less
   > volatility, but more severe tail events — is compatible with the idea that expanding private
   > credit may be safe for small shocks, but dangerous for big shocks." (p. 47)
7. **International synchronisation rises with leverage.** "the correlation of local and “world”
   annual growth rates of real GDP per capita is highly correlated with leverage measured by
   credit/GDP" (p. 42).

**Candidate macrobot checks** (not yet implemented). On JST R6, using 10-year rolling windows
per country with country fixed effects:

- (a) Regress the skewness of real-GDP-per-capita growth (from `rgdpbarro`) on credit/GDP
  (`tloans/gdp`). The slope should be negative post-WW2.
- (b) The same regression for the s.d. should give a slope ≤ 0.
- (c) Correlation of Δlog real credit with Δlog real GDP per capita, pre- vs post-WW2: it should
  roughly double.

Tolerance: signs only. The paper reports binscatters, not point estimates.

## Reproduction notes

- **Our ingestion:** `src/macrobot/data/intl/crises.py::JSTSource` downloads R6 from
  `macrohistory.net`. It exposes `JST_LOANS_GDP_<CC>` (`tloans/gdp`), `JST_HH_LOANS_GDP_<CC>`
  (`thh/gdp`), `JST_BUS_LOANS_GDP_<CC>` (`tbus/gdp`), `JST_REAL_LOANS_<CC>` (`tloans/cpi`),
  `JST_HPI_REAL_<CC>` (`hpnom/cpi`), `JST_UNEMP_<CC>`, and the `crisisJST` crisis-start dates.
  The JST annual modeling table is built in `data/intl/modeling.py::jst_annual_panel()`.
- **Downstream users:**
  - `models/credit/crisis_logit.py`: the Schularick-Taylor logit on `tloans/cpi` and the
    `scoring`/`global` specs on household/business loans to GDP and real house prices.
  - `models/credit/panel_local_projections.py::jst_lp`: annual LPs of real GDP per capita
    (`rgdpbarro`) and unemployment on 3-year changes in household and business loans to GDP.
  - `models/credit/credit_cycle_validation.py`: the Schularick-Taylor reproduction.
- **Why `jst_lp` starts in 1950.** Its docstring says "the household / business split is thin
  before". Table 1 supports this: household and business lending start between 1945 and 1990 for
  most countries, and as late as 1990 (Netherlands) or 1978–79 (Norway, Portugal). Pre-1950
  household/business regressions rest on a handful of countries. Total loans (`tloans`) go back to
  1870–1900 almost everywhere, which is why the Schularick-Taylor spec can use the full sample.
- **Definition match:** JST credit is bank lending only. The quarterly BIS credit series we score
  on include bonds and non-bank lenders. That mismatch is the source of the caveat in
  `crisis_logit.py` and in `docs/crisis_logit.md`.
- **Citation in code:** the JST database citation in `crises.py` ("Jordà, Schularick & Taylor
  2017 … NBER Macroeconomics Annual 31") is correct. R6 has 18 countries and runs to 2020, while
  the paper describes the 17-country vintage that runs to 2013.

## Relevance to credit / rates

This paper is the data foundation for all our long-run credit-cycle work. Its headline fact suits
a credit desk directly: leverage dampens ordinary volatility but fattens the left tail. Calm
macro data in a high-leverage economy is therefore not reassurance. The distribution of outcomes
is skewed, so downside-tail measures such as GDP-at-Risk and crisis probabilities matter more
than point forecasts. The mortgage-driven nature of the credit surge explains why our models give
the household credit build-up such a large role (`panel_local_projections`, `crisis_logit`).

---

## Plain-English filing

**Core assumptions.** You can learn how finance shapes business cycles by looking at 150 years
of data across 17 rich countries rather than post-war America alone. "Leverage" means bank loans
to households and firms as a share of GDP.

**Core technique.** Collect the data, date booms and busts, then ask how ordinary business-cycle
statistics (growth, volatility, skewness, correlations) change with the level of leverage.

**How to read it.** Since the 1970s, rich economies have borrowed far more than ever before,
mostly through mortgages. More debt has meant longer, smoother expansions but nastier crashes.
Recessions after credit-heavy booms are deeper, and global cycles move together more. Calm
conditions in a highly levered economy mean the risk is concentrated in the tail.
