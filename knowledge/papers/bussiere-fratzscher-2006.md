# Towards a new early warning system of financial crises (Bussière & Fratzscher, 2006)

**Citation:** Bussière, M., & Fratzscher, M. (2006). "Towards a new early warning system of financial crises." *Journal of International Money and Finance*, 25(6), 953–973. Open version: ECB Working Paper No. 145, May 2002.
**Link:** open WP: https://www.ecb.europa.eu/pub/pdf/scpwps/ecbwp145.pdf · journal record and abstract: https://ideas.repec.org/a/eee/jimfin/v25y2006i6p953-973.html
**Family:** credit
**Status:** summarized (from ECB WP 145; the 2006 JIMF text was not retrieved)

> **Source and page convention.** All quotes come from ECB Working Paper 145 (May 2002),
> retrieved from the ECB URL above. Page numbers are the WP's printed page numbers. The JIMF
> abstract on IDEAS is identical to the WP abstract quoted below. Quotes are verbatim from the
> PDF text layer with line breaks joined. The PDF stores curly quotes and apostrophes as
> Windows-1252 control characters. They are rendered here as “ ” ’.

## One-line contribution

A binary crisis/no-crisis early-warning model mixes **post-crisis recovery periods** into the
"no-crisis" baseline. Recovery data look nothing like normal times, so the estimates are biased.
That is the **post-crisis bias**. BF fix it with a three-state multinomial logit (tranquil /
pre-crisis / post-crisis) and get a better crisis forecast.

## Model

- **Crisis event** (p. 9): a currency crisis CC_{i,t} = 1 when the exchange-market-pressure index
  is at least two standard deviations above the country's mean EMP. EMP is a precision-weighted
  average of changes in the real effective exchange rate, the real interest rate and reserves:
  > "we define a currency crisis (CC i,t) as the event when the exchange market pressure
  > (EMPi,t) variable is two standard deviations (SD) or more above its country average EMPi"
  > (p. 9)

  (subscripts as they appear in the text layer).
- **Three-outcome dependent variable** (eq. 10, p. 21). Y = 1 if a crisis starts in the next 12
  months, Y = 2 during the crisis and the 12 months after it ends, and Y = 0 otherwise:
  > "a post-crisis/recovery regime for the crisis itself and 12 months following the end of the
  > crisis" (p. 21)
- **Dating the end of the recovery regime** (pp. 21–22):
  > "To date the end of regime 2, we used a strong empirical observation for the countries
  > included in the sample: the return to normal generally occurred 12 months after the last
  > observation for which the EMP index was above the critical threshold." (pp. 21–22)
- Multinomial logit with Y = 0 as the base. Regressors are contemporaneous, and the
  dependent variable is forward-looking.

## Key assumptions: the post-crisis bias argument

Abstract (p. 4; identical in the JIMF abstract on IDEAS):

> "It is shown that EWS approaches based on binomial discrete-dependent-variable models can be
> subject to what we call a post-crisis bias. This bias arises when no distinction is made
> between tranquil periods, when economic fundamentals are largely sound and sustainable, and
> crisis/post-crisis periods, when economic variables go through an adjustment process before
> reaching a more sustainable level or growth path." (p. 4)

§4.1, "Explaining the post-crisis bias" (p. 19):

> "The “post-crisis bias” implies that the econometric results of models that try to explain or
> predict crises can at least in part, or even fully be explained by the behavior of the
> independent variables during and directly after a crisis." (p. 19)

> "Instead, what EWS models with two outcomes do is comparing the pre-crisis observations with
> the observations both during tranquil periods and post-crisis/recovery periods. This can lead
> to an important bias because the behavior of the independent variables is very different
> during tranquil times as compared to recovery episodes." (p. 19)

> "They should not be included in an analysis of anticipating crises because one can not extract
> meaningful information about the sustainability and vulnerability of a country’s economic
> fundamentals by looking at crisis and post-crisis observations." (p. 20)

§4.2, "How to address the post-crisis bias". The paper gives two remedies; we use the first:

> "There are at least two ways of tackling the post-crisis bias. The first, crudest way would be
> to drop out all post-crisis observations from the data and then to estimate the standard two
> outcome discrete-dependent-variable model, as done for example in Demirguc-Kunt and
> Detragiache (1998)." (p. 20)

> "The drawback of such a method is that it ignores data that potentially could provide valuable
> information, for instance on how the economic variables behave during recoveries and when or
> whether economic variables return to levels of tranquil or normal times. A second and our
> preferred alternative is a discrete-dependent-variable approach with more than two outcomes,
> in our case a multinomial logit model." (pp. 20–21)

## Data

- Monthly data on 32 open emerging markets (abstract). The benchmark sample is 20 core countries,
  1993–2001 (Table 12 title, p. 24: "12-month multinomial logit model, 20 core countries,
  1993-2001").
- Six benchmark regressors: real-exchange-rate overvaluation, lending boom, short-term
  debt/reserves, current account/GDP, financial contagion and growth.
- Signals use a 20 % probability threshold (p. 15).

## Results to reproduce

**Evidence for the bias** (Table 11, p. 19: means over the 20-country sample):

| indicator | year before crisis (Y=1) | normal (Y=0) | year after crisis (Y=2) | Y=0 or Y=2 |
|---|---|---|---|---|
| Overvaluation | 10.71 | 0.38 | −7.50 | −1.56 |
| Lending boom | 41.55 | 8.15 | 18.38 | 10.70 |
| Growth | 3.92 | 5.95 | −0.47 | 4.38 |

Pooling the post-crisis years into the baseline moves its mean. For growth, the gap between
pre-crisis and baseline shrinks from 2.03 (5.95 − 3.92) to 0.46 (4.38 − 3.92). That is our
arithmetic on their table.

**Coefficients flip in the recovery regime** (p. 24):

> "Here the coefficients are not only substantially different from the pre-crisis period but
> they change their sign in some cases." (p. 24)

**Forecast gain** (p. 24):

> "Moving from the simple logit to the multinomial logit helps increase the percentage of
> correctly predicted crises from to 66.7% to 73.7% while reducing false alarms from 50% to
> 44.1%. Similarly, the conditional probability of experiencing a crisis when an alarm was issued
> rises from 50% to 55.9%." (p. 24; "from to" [sic])

## Reproduction notes

- **What macrobot uses:** BF's "first, crudest way" (p. 20), which drops post-crisis
  observations and keeps a binary logit. We do not use their preferred multinomial logit.
- **Module:** `src/macrobot/models/credit/crisis_logit.py`, `jst_crisis_frame()` with
  `CrisisLogitConfig.post_crisis = 4`:
  - `since` is the number of years since the latest JST crisis-start year (`crisisJST == 1`).
  - Rows with `0 <= since <= 4` are dropped (`in_post_crisis`). That is **the crisis-start year
    plus the 4 following years**: 5 annual observations per crisis.
  - The outcome is y_t = 1 if a crisis starts in t+1..t+2 (`horizon = 2`). World-war years are
    also dropped.
  - Report `docs/crisis_logit.md` (2026-12-20): spec `st` has n = 1,718, 127 crisis-ahead
    observations and in-sample AUC 0.681. Spec `scoring` / `global` has n = 941, AUC 0.769 /
    0.867.
- **Differences from BF (our interpretation):**
  - BF's post-crisis regime runs from crisis onset to **12 months after the crisis ends**, so its
    length varies with each crisis. JST gives only start years, so we use a **fixed 5-year window
    from the start**. A 5-year window is consistent with Laeven-Valencia's 5-year duration cap,
    but it is a heuristic, not BF's rule.
  - BF's crises are monthly currency crises in EMs. Ours are annual systemic banking crises in 18
    advanced economies (JST).
  - BF's own caveat applies: dropping the recovery years throws away information about recoveries.
- **Where the bias is handled with better dates:** the ESRB database separates the acute and
  post-crisis phases explicitly, citing BF (Lo Duca et al. 2017, pp. 12–14; see
  `lo-duca-et-al-2017.md`). The quarterly crisis targets (`crisis_indicator()` in
  `data/intl/crises.py`) mask only through the ESRB end-of-crisis-management date, not through
  the "back to normal" date.
- **Test:** `tests/test_crisis_logit.py::test_outcome_window_and_post_crisis_exclusion`.

## Relevance to credit / rates

Without this correction, a crisis-probability model learns that "low growth and collapsing
credit" precede crises, when those are the crisis aftermath. That inflates apparent skill and
produces false signals during recoveries. Exactly then, a credit desk most needs the model to
say "normal times are returning" rather than "danger". Dropping or separately modelling
post-crisis years keeps the baseline equal to genuinely normal times.

---

## Plain-English filing

**Core assumptions (in words).** "Before a crisis", "normal times" and "cleaning up after a
crisis" are three different states of the world. Lumping the clean-up period into "normal"
makes normal look worse than it is and blurs the warning signs.

**Core modeling technique (in words).** Label each month as pre-crisis (a crisis within 12
months), recovery (during the crisis and the 12 months after it), or tranquil. Then fit a
three-way logit instead of a yes/no logit. The cruder fix, which macrobot uses, is to delete the
crisis and recovery years and fit a yes/no logit on the rest.

**How to read the output.** A crisis probability from a model that ignores the post-crisis bias
is contaminated by recovery dynamics. In macrobot, the JST crisis logit never sees the crisis
year or the 4 years after it. Its probabilities compare build-up years only against tranquil
years.
