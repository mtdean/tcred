# Credit Booms Gone Bust: Monetary Policy, Leverage Cycles, and Financial Crises, 1870–2008 (Schularick & Taylor, 2012)

**Citation:** Schularick, M., & Taylor, A. M. (2012). "Credit Booms Gone Bust: Monetary Policy, Leverage Cycles, and Financial Crises, 1870–2008." *American Economic Review*, 102(2), 1029–1061. (Draft: NBER Working Paper 15512, November 2009, revised July 2011.)
**Link:** https://doi.org/10.1257/aer.102.2.1029 · NBER page: https://www.nber.org/papers/w15512 · full text read for this note: https://www.frbsf.org/schularick_taylor.pdf (working-paper draft, "First version: November 2009 This version: February 2010")
**Family:** credit
**Status:** reproduced (qualitatively) — `models/credit/crisis_logit.py` spec `st` and `models/credit/credit_cycle_validation.py::schularick_taylor`

> **Source caveat.** NBER refused scripted downloads (HTTP 403) and the AER PDF is paywalled,
> so every quote and number below comes from the **February 2010 working-paper draft** hosted
> at frbsf.org (URL above). Page numbers are the draft's printed page numbers (PDF page = printed
> + 1). The AER 2012 version was revised (NBER revision July 2011), so table numbers, AUROCs
> and page numbers there may differ. Check against the AER text before citing AER pages.
> Subscripts in equations were flattened by PDF text extraction. They are reproduced as extracted.

## One-line contribution

Built a new 14-country annual dataset of bank credit for 1870–2008 and showed that lagged
real bank-loan growth predicts systemic banking crises: financial crises are "credit booms gone
wrong". Credit predicts crises better than money does, and this is especially true after WW2.

> "Importantly, we demonstrate that credit growth is a powerful predictor of financial crises,
> suggesting that such crises are “credit booms gone wrong” and that policymakers ignore credit
> at their peril." (Abstract, unnumbered title page; https://www.frbsf.org/schularick_taylor.pdf)

## Model

A panel binary-outcome forecasting model of crisis in country *i*, year *t*:

> "OLS Linear Probability: pit = b0i + b1(L) D log CREDITit + b2(L) Xit + eit ,  Logit:
> logit(pit) = b0i + b1(L) D log CREDITit + b2(L) Xit + eit ,  where logit(p)=ln(p/(1–p)) is the
> log of the odds ratio and L is the lag operator." (p. 18)

> "The CREDIT variable will usually be defined as our total bank loans variable deflated by the
> CPI. The lag polynominal b1(L), which contains only lag orders greater than or equal to 1, will
> be the main object of study" (p. 18; "polynominal" sic)

> "The dependent variable is a dummy equal to one when there is a banking crisis according to our
> definitions, and otherwise zero." (p. 18)

**Baseline specification:** a logit with country fixed effects on five lags (L1–L5) of
Δlog(real bank loans), with no other controls:

> "We accordingly adopt Column 5, the Logit model with country effects but without
> time-effects, as our preferred baseline specification henceforth." (p. 20)

Why five lags:

> "Formal lag selection procedures (AIC, BIC, and likelihood ratio tests) suggest we could in most
> cases use just two lags of CREDIT; however higher order lags are sometimes significant, as can
> be seen in Table 2, and credit booms are typically considered phenomena that last for many
> years, so we maintain 5 lags as our initial specification." (p. 18, footnote 9)

Why there are no year effects in the logit. Year effects are strongly significant in the OLS
model (AUROC 0.943), but they cannot be known ex ante:

> "Thus, from now on, given our focus on prediction, we study only models without time effects."
> (p. 18)

**Evaluation:** the area under the ROC curve (AUROC), plus a post-1983 out-of-sample test that
uses rolling regressions.

## Key assumptions

- **Crisis definition:** documentary, following Bordo et al. and checked against Laeven-Valencia:
  > "In line with the previous studies we define financial crises as events during which a
  > country’s banking sector experiences bank runs, sharp increases in default rates accompanied
  > by large losses of capital that result in public intervention, bankruptcy, or forced merger of
  > financial institutions." (p. 13)
- **Credit = bank loans to the domestic non-financial private sector:**
  > "Total lending or bank loans is defined as the end-of-year amount of outstanding domestic
  > currency lending by domestic banks to domestic households and non-financial corporations
  > (excluding lending within the financial system)." (p. 5)
- **Country effects are not significant** (χ² test p = 0.857 in the baseline, Table 3 col. 5),
  so pooled and country-FE logits give nearly the same AUROC (0.659 vs 0.697).
- **The sign pattern carries information:** the first lag is negative and the second is large and
  positive:
  > "The difference between the first and second lag coefficients is also suggestive; the former
  > is negative and the latter large and positive, confirming that when the second derivative of
  > credit changes sign we can see that trouble is likely to follow" (p. 20)
- **Not causal.** This is a forecasting framework. War years are excluded, as Table 5's notes
  refer to "non-war years".

## Data

- Annual, 1870–2008, 14 developed countries ("we assembled a new annual dataset covering 14
  countries over the years 1870–2008", p. 5). Discrepancy in the draft: the country list on p. 6
  names only 13 countries (US, CA, AU, DK, FR, DE, IT, JP, NL, NO, ES, SE, UK; Switzerland is the
  likely omission), and p. 18 says "our long-run annual data for 12 countries", while Table 3
  reports 14 groups.
- Logit sample: "In this long and narrow panel there are 1285 observations over 14 countries,
  with an average of about 93 observations per country." (p. 18) The unconditional crisis
  frequency is "just under 4 percent" (p. 19).
- Regressor: Δlog(loans/P), i.e. total bank loans deflated by the CPI. Robustness variants use
  broad money, narrow money, loans/GDP and loans/broad money (Table 4), and add 5 lags of real GDP
  growth, inflation, nominal or real short rates, or Δ(I/Y) (Table 6).
- This dataset is the ancestor of the JST Macrohistory Database (see
  `jorda-schularick-taylor-2017.md`). We use JST R6 (`data/intl/crises.py::JSTSource`).

## Results to reproduce

Source: working-paper draft, Table 3 (p. 19), Table 4 (p. 23), Table 5 (p. 24), Table 6
(p. 27), and the text on pp. 20–21.

| spec (draft numbering) | estimator | n | sum of lag coefs | AUROC (se) |
|---|---|---|---|---|
| Table 3 col 1 | OLS pooled | 1285 | 0.345 | 0.659 (0.0373) |
| Table 3 col 2 | OLS country FE | 1285 | 0.361 | 0.698 (0.0380) |
| Table 3 col 3 | OLS country + year FE | 1285 | 0.403 | 0.943 (0.0093) |
| **Table 3 col 4** | **Logit pooled** | 1285 | 9.311 | **0.659 (0.0374)** |
| **Table 3 col 5 = Table 4 col 6 (baseline)** | **Logit country FE** | 1285 | 10.02 | **0.697 (0.0388)** |
| Table 4 col 7 | baseline, broad money instead of loans | 1361 | 12.23 | 0.689 (0.0332) |
| Table 4 col 8 | baseline, narrow money | 1394 | 3.235 | 0.629 (0.0382) |
| Table 4 col 9 | baseline, loans/GDP | 1258 | 17.87 | 0.728 (0.0369) |
| Table 5 col 11 / 12 | baseline, pre- / post-WW2 | 488 / 775 | 16.64 / 8.876 | 0.717 / 0.736 |
| Table 5 col 14 | post-WW2, broad money | 776 | 9.595 | 0.655 |
| Table 6 cols 15–19 | baseline + 5 lags of a control | 1021–1285 | 10.39–15.92 | 0.711–0.756 |

Baseline logit lag coefficients (Table 3 col 5): L1 −0.108, **L2 7.215\*\*\***, L3 1.785, L4 0.0517,
L5 1.073. Pseudo-R² 0.0596. The sum of marginal effects at the means is 0.285 (Table 4).

> "for our baseline model AUROC=0.697 with a standard error of just 0.039." (p. 20)

Out of sample (text only, no table):

> "To put our model to a sterner test, we limited the forecast sample to the post-1983 period
> only (325 country-year observations) and compared in-sample and out-of-sample forecasts" … "The
> in-sample forecast produced an even higher AUROC=0.787 (s.e. = 0.061), but the out-of-sample
> also proved informative, with an AUROC=0.674 (s.e. = 0.073)" (p. 21; the line-break hyphen
> in "out-of-sample" was rejoined)

**Targets for macrobot and our numbers:**

| check | paper (draft) | macrobot | tolerance / verdict |
|---|---|---|---|
| in-sample AUC, credit-only logit | 0.659 pooled / 0.697 country FE | `crisis_logit` spec `st`: **0.681** (n = 1,718, 1875–2018) · `credit_cycle_validation`: **0.688** (n = 2,095, 72 crises, 1870–2020) | inside the paper's ±1 se band (≈ ±0.04): **pass** |
| out-of-sample AUC | 0.674 (post-1983, rolling) | `st` expanding window from 1985: **0.670** · leave-one-country-out **0.659** (`st`) / **0.673** (validation) | within 0.01 of the paper's figure: **pass** |
| dominant lag | L2 (crisis in *t*, loans to *t*−2) | `st` (lags 0–4, outcome *t*+1..*t*+2): largest coef on "t-1" (+0.45 per SD, z = 4.6), i.e. two years before a *t*+1 crisis | consistent with the paper |
| sum of lags | positive, significant | `st`: positive (+0.69 per SD), and the validation check requires a positive sum | **pass** |
| credit beats money post-WW2 | 0.736 vs 0.655 | not implemented | open |

Current repo test (`crisis_logit.reproduce()`): in-sample AUC ≥ 0.62 with a positive sum of lag
coefficients. The paper supports tightening this to **AUC ∈ [0.62, 0.74]** (0.697 ± 1 se).

## Reproduction notes

- **Modules:** `src/macrobot/models/credit/crisis_logit.py` (spec `st`, plus the extensions
  `scoring` and `global`). Report: `docs/crisis_logit.md`. Also
  `src/macrobot/models/credit/credit_cycle_validation.py::schularick_taylor`, which is closer
  to the paper: lags 1–5 and a same-year crisis dummy. Report: `docs/international_validation.md`.
- **How our design differs** (our choices, not the paper's):
  1. Outcome: crisis start in *t*+1..*t*+2 using data through *t*, with lags 0–4. The paper
     uses a crisis dummy in year *t* with lags 1–5. With our timing the "t-1" coefficient lines up
     with their L2, and the results agree on it.
  2. We drop the crisis year and the 4 years after it (Bussière-Fratzscher post-crisis bias
     correction). The draft does not.
  3. Pooled logit with country-clustered SEs. The paper's baseline has country dummies (not
     significant). Its pooled column (0.659) is therefore the like-for-like comparison for our
     pooled AUC (0.681).
  4. Regressors are standardised, so coefficients are per SD. The paper uses raw Δlog, so the
     coefficient magnitudes are not comparable. Compare signs, lag pattern and AUC only.
  5. Data: JST R6, 18 countries including Ireland, Belgium, Finland, Portugal and Switzerland,
     crisis coding `crisisJST`. The paper has 14 countries and its own Appendix Table 1
     coding, so crisis counts differ.
- **Gotchas:** the crisis outcome is rare (≈ 4% in the paper, 7.4% under our 2-year window), so
  report AUC rather than accuracy. Exclude war years. Real loans = `tloans / cpi` in JST.
- **Docstring fix:** `crisis_logit.py` and `credit_cycle_validation.py` say "their credit-only
  models report AUROCs around 0.7, exact table values to be added in knowledge/". The exact values
  are 0.659 (pooled logit) and 0.697 (baseline country-FE logit), in Table 3 of the WP draft.

## Relevance to credit / rates

This is the founding result of credit-cycle early warning. Real loan growth over the past 2–5
years is the single most robust long-run predictor of a systemic banking crisis in advanced
economies. For a credit desk, it means the build-up of leverage is the slow-moving state variable
behind default waves and spread blow-outs, and it can be watched years ahead. The AUROC around 0.7
is a realistic ceiling for credit-only models. Our `global` spec reaches 0.84 out of sample by
adding a cross-country credit term, which goes beyond this paper.

---

## Plain-English filing

**Core assumptions.** Banking crises are not random bad luck. They tend to follow years in which
bank lending grew much faster than prices. Each country's crisis odds depend on how fast lending
grew in each of the previous five years.

**Core technique.** A logistic regression across 14 countries and about 130 years: crisis this
year (yes/no) on loan growth one to five years ago. The model is scored by how well it ranks
crisis years above calm years (AUROC: 0.5 is a coin toss, 1 is perfect).

**How to read the output.** An AUROC of about 0.7 means that if you pick a random crisis year and
a random calm year, the model gives the crisis year the higher score about 70% of the time. That
is useful but far from certain. The signal peaks about two years after the burst of lending, so a
lending boom that is just starting to slow is the classic warning sign.
