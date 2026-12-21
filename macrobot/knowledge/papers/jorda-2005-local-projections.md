# Estimation and Inference of Impulse Responses by Local Projections (Jordà, 2005)

**Citation:** Jordà, Ò. (2005). "Estimation and Inference of Impulse Responses by Local Projections." *American Economic Review*, 95(1), 161–182. (Working-paper precursor: "Model-Free Impulse Responses", UC Davis, August 2003, revised January 2004.)
**Link:** https://doi.org/10.1257/0002828053828518 · full text read for this note (AER pagination): https://www3.nd.edu/~nmark/Climate/Jorda%20-%20Local%20Projections.pdf · working paper also read: https://econwpa.ub.uni-muenchen.de/econ-wp/mac/papers/0403/0403016.pdf
**Family:** other (econometric method)
**Status:** summarized. It is the estimation method in `src/macrobot/models/credit/panel_local_projections.py`: our panel version has country fixed effects, an observed regressor instead of an identified shock, and Driscoll-Kraay inference.

> **Source note.** UC Davis refused scripted downloads (HTTP 403). The quotes come from a copy
> of the published AER article on a Notre Dame course page (URL above), and page numbers are AER
> page numbers (161–182). That copy's PDF text flattens the math into font codes, so the
> equations below are **our transcription**, and the quotes avoid inline symbols. Where a symbol
> sits inside a quoted sentence it is replaced by "…". Ligatures and end-of-line hyphenation are
> normalized. The January 2004 working paper ("Model-Free Impulse Responses") has the same
> equations with older wording; we did not quote it.

## One-line contribution

Estimate an impulse response by running a separate direct regression for each horizon,
instead of iterating a VAR forward. This is simple OLS, more robust to misspecification, and its
standard errors come straight from HAC regression output. It became the standard tool for
"what happens h periods after X," including the whole credit-boom/bust literature (Jordà-
Schularick-Taylor; Mian-Sufi-Verner).

> "The central idea consists in estimating local projections at each period of interest rather
> than extrapolating into increasingly distant horizons from a given model, as it is done with
> vector autoregressions (VAR)." (Abstract, p. 161)

## Model

**Impulse response as a difference of forecasts, eq. (1), p. 163** (our transcription):

    IR(t, s, d_i) = E(y_{t+s} | v_t = d_i ; X_t) − E(y_{t+s} | v_t = 0 ; X_t),   s = 0, 1, 2, ...

Here X_t ≡ (y_{t−1}, y_{t−2}, ...)′, v_t are the reduced-form disturbances, and the columns d_i
of D are the "experimental shocks" (identification is left to the user).

**Local projections, eq. (2), p. 163** (our transcription):

    y_{t+s} = α^s + B^{s+1}_1 y_{t−1} + B^{s+1}_2 y_{t−2} + ... + B^{s+1}_p y_{t−p} + u^s_{t+s},   s = 0, 1, ..., h

**Impulse response, eq. (3), p. 163:** IR̂(t, s, d_i) = B̂^s_1 d_i, with the normalization
B^0_1 = I.

> "I denote the collection of h regressions in (2) as local projections, a term aptly evocative
> of nonparametric considerations." (p. 163)

- One regression per horizon, estimated equation by equation: "consistency does not require
  that the sequence of h system regressions in (2) be estimated jointly" (p. 164).
- The lag length can vary by horizon: "the maximum lag p (which can be determined by
  information criteria, for example) need not be common to each horizon s" (p. 163).
- **Relation to a VAR (eqs. 8–12, pp. 164–165).** If the DGP is a VAR, B^{s+1}_1 = F^{s+1}_1
  (the VAR's iterated companion-form block) and the LP error is the moving average
  u^s_{t+s} = v_{t+s} + F^1_1 v_{t+s−1} + ... + F^s_1 v_t. So LP and VAR estimate the same response,
  and the LP is just less efficient when the VAR is correct.

## Key assumptions

- **No correct DGP needed.** The VAR route "is justified only if the model coincides with the
  DGP" (p. 162). LPs need only that the direct projection is consistent: the residuals "are a
  moving average of the forecast errors from time t to t … s and therefore uncorrelated with the
  regressors" (p. 163; the "…" is a "+" sign lost in extraction).
- **Inference: serial correlation from overlapping horizons → HAC.** This is the central
  inference point:
  > "This poses no difficulty, however, as the error terms … in expression (13) will follow some
  > form of moving-average structure whose order is a function of the horizon s. Thus, impulse
  > responses can be calculated by univariate regression methods with a heteroskedasticity and
  > autocorrelation (HAC) robust estimator, with little loss of efficiency." (p. 166)

  > "In practice the DGP is unknown and it is preferable to make as few assumptions as possible
  > on its specification. Thus valid inference for local projection impulse responses can be
  > obtained with HAC robust standard errors." (p. 166)
- **Bandwidth grows with the horizon.** In the Monte Carlo the paper uses Newey-West errors and
  notes: "The Newey-West lag correction is selected to increase with s, the horizon of the
  impulse response being considered." (footnote 12, p. 171) No formula is given.
- **Joint inference is easy.** The response coefficients are ordinary regression coefficients,
  so a HAC covariance matrix gives joint and pointwise tests. A VAR would need delta-method or
  bootstrap approximations instead (pp. 165–166).
- **Efficiency cost is small.** Monte Carlo (Section III, Table 1): "The Newey-West corrected
  standard errors based on single equation estimates of the local linear projections are
  virtually identical to the Monte Carlo standard errors from the VAR, particularly for the
  variables EM and P." (p. 172)

## Data

The application (Section IV) is a small US new-Keynesian system: output gap, inflation and the
federal funds rate. It uses cubic projections with threshold effects (inflation threshold
4.75 %, fed funds threshold 6 %; Figure 6, p. 179). The Monte Carlo uses the Evans-Marshall
(1998) VAR(12) DGP with 500 replications (Figures 1–2). None of this data matters for our use.
The paper matters to us only as a method.

## Results to reproduce

There are no numerical targets for our use. Two qualitative properties are worth a unit test:
1. **LP equals VAR when the VAR is the DGP.** On data simulated from a known VAR(1), the
   horizon-s LP slope on y_{t−1} should match F^s within sampling error (eqs. 10–12).
2. **HAC coverage.** On simulated data with MA(h) errors, the 90 % HAC band with a bandwidth
   that grows with h should cover the true response about 90 % of the time. A plain OLS band
   will under-cover at long horizons.

## Reproduction notes

- **Module:** `src/macrobot/models/credit/panel_local_projections.py` (`lp_frame`, `fit_lp`,
  `driscoll_kraay`; annual version `jst_lp`). Docs: `docs/panel_local_projections.md`.
- **Our equation** (module docstring) is the panel version of (2):

      y_{i,t+h} − y_{i,t−1} = α^h_i + β^h′ x_{i,t} + Σ_{l=1..L} γ^h_l Δy_{i,t−l} + ε_{i,t+h},   h = 1..12 (quarters) or 1..5 (years, JST)

- **Differences from Jordà (2005), all deliberate:**
  1. *Dependent variable.* We use the cumulative change y_{t+h} − y_{t−1}, not the level
     y_{t+s}. With lagged Δy as controls this is the same projection reparameterized, and it
     reads directly as "cumulative change after h."
  2. *Impulse.* Jordà's response is B̂^s_1 d_i for an identified shock d_i. Ours is the slope on
     an *observed, standardized* indicator x_{i,t} (credit build-up, credit gap, house prices,
     DSR). It is a predictive response per one-SD move and is not structural. The module
     docstring says so.
  3. *Panel.* We add country fixed effects (within transformation) and pool across countries.
     Jordà is single-country.
  4. *Inference.* We use Driscoll-Kraay (Bartlett kernel), a panel analogue of the Newey-West
     HAC errors Jordà recommends. It also handles cross-country correlation. Our bandwidth is
     **h + 1**, which follows Jordà's guidance that the lag correction should "increase with s":
     the LP error for y_{t+h} − y_{t−1} spans shocks dated t..t+h, an MA(h). Bands are 90 %.
- **Headline numbers produced with this machinery:** household credit/GDP (3-year change) →
  unemployment +0.98 pp per one SD at h = 12 quarters (t 3.6, ~29 countries). On JST: real GDP
  per capita −2.49 % and unemployment +0.36 pp after 5 years. See `mian-sufi-verner-2017.md`.
- **Gotchas:** sample size shrinks as h grows, because the last h periods have no outcome. Our
  output tables report n per horizon. LP responses at long horizons are noisy and can zig-zag
  because no VAR structure smooths them; read neighbouring horizons together.

## Relevance to credit / rates

LPs are how we turn "credit indicators are stretched today" into "expected extra unemployment,
NPLs and bankruptcies 1–3 years out," the loss-scenario translation a credit desk needs.
Because each horizon is its own regression, adding a boom hinge (state dependence) or a new
indicator is a one-line change. A VAR would have to be re-specified for each of those changes.

---

## Plain-English filing

**Core assumptions (in words).** You don't need the right model of the whole economy to measure
what tends to happen h periods after something moves. Ask the data directly, one horizon at a
time.

**Core modeling technique (in words).** For each horizon h, regress the outcome h periods ahead
on today's variable of interest plus some lags, and keep the slope. The string of slopes across
h is the impulse response. Because the h-period windows overlap, the errors are autocorrelated,
so use HAC (Newey-West-type) standard errors with a window that widens with h.

**How to read the output.** Each point on the curve answers "if X is one unit (here, one SD)
higher today, how much higher is Y after h periods, on average?" The band shows HAC uncertainty.
In our panel it is predictive, not causal.
