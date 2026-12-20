# Consistent Covariance Matrix Estimation with Spatially Dependent Panel Data (Driscoll & Kraay, 1998)

**Citation:** Driscoll, J. C., & Kraay, A. C. (1998). "Consistent Covariance Matrix Estimation with Spatially Dependent Panel Data." *Review of Economics and Statistics*, 80(4), 549–560. (Working paper: "Spatial Correlations in Panel Data", World Bank Policy Research Working Paper 1553, December 1995.)
**Link:** https://ideas.repec.org/a/tpr/restat/v80y1998i4p549-560.html (published version; paywalled) · full text read for this note (WPS 1553): https://documents.worldbank.org/curated/en/944831468739460842/pdf/multi0page.pdf
**Family:** other (econometric method)
**Status:** summarized. It is the inference method in `src/macrobot/models/credit/panel_local_projections.py::driscoll_kraay`. Our function was checked numerically against `statsmodels` `cov_nw_groupsum` and matches to machine precision (see Reproduction notes).

> **Source caveat.** The REStat article is paywalled. All quotes come from the **December 1995
> World Bank working paper** (URL above), a scanned document. The text was OCR'd and **every
> quote was checked against the page image**, including the theorem on p. 8. The published
> version may differ in wording, Monte Carlo design and pagination, especially the bandwidth
> condition. Page numbers are the WP's printed numbers (PDF page = printed + 4).

## One-line contribution

Make Newey-West work for panels in which units (countries) are correlated with each other:
sum the score x_it·e_it across units in each period, then apply an ordinary time-series HAC
estimator to that single series. The resulting standard errors are robust to
heteroskedasticity, serial correlation, and arbitrary contemporaneous and lagged
cross-sectional correlation, for any N, as long as T is large.

> "we have "collapsed" the cross-sectional dimension of the problem to a single time-series
> observation by averaging over the N cross-sectional units in each period." (p. 5)

## Model

**Setup (Section 2.1, pp. 4–5).** Pooled OLS y_it = x_it β + ε_it, i = 1..N, t = 1..T. Define the
cross-sectional average score (our transcription of eq. 3):

    h_t = N⁻¹ Σ_i x_it ε_it,     √T(β̂_OLS − β) = Q_T⁻¹ T^{-1/2} Σ_t h_t        (eq. 4)
    V_T = Q_T⁻² · T⁻¹ Σ_t Σ_s E[h_t h_s] = S_T / Q_T²                         (eq. 5)

> "Given appropriate conditions on the h_t, we can apply standard time-series non-parametric
> covariance matrix estimation techniques such as those employed by Newey and West to obtain a
> consistent estimate of S_T, and hence of V_T." (p. 5; subscripts as printed)

**Estimator (Theorem, p. 8)**, stated for GMM with OLS as a special case (our transcription of
the displayed formula; the wording around it is quoted):

    V̂_T = D̂_T⁻¹ ( T⁻¹ Σ_{j=−m(T)}^{m(T)} w(j,m) Σ_t h(θ̂, z_t) h(θ̂, z_{t−j})′ ) D̂_T⁻¹′

> "is a consistent estimator of V_T as T→∞ for any N (including N→∞), where
> w(j,m)=1-j/(m(T)+1), m(T)=O(T^{1/3}) and D̂_T is a consistent estimator of D_T." (p. 8)

**OLS recipe (p. 9):**
> "Thus to implement this technique, first obtain the usual OLS coefficient estimate. Next
> construct the sequence of cross-sectional averages h_t using the estimated residuals from the
> OLS specification (i.e. h_t=N⁻¹Σ_{i=1}^N x_it(y_it-bx_it), where b is the OLS estimate of β) and
> insert this into the definition of S_T to obtain its consistent estimate." (p. 9)

**Fixed effects (footnote 5, p. 9):**
> "One method to apply the theorem to this model is to transform the data by taking deviations
> from unit means and rewriting as above" (p. 9, fn. 5)

## Key assumptions

- **Cross-sectional dependence is unrestricted contemporaneously; lagged dependence must die
  out over time:**
  > "In particular, we can obtain consistent estimates of standard errors in the presence of
  > arbitrary contemporaneous cross-sectional correlations, as well as lagged cross-sectional
  > correlations which are restricted to become small only as the time interval separating the
  > two observations becomes large." (p. 3)

  Formally z_it is an α-mixing random field whose mixing restricts only the *time* distance, so
  equicorrelation, group structures and factor structures with heterogeneous loadings are all
  allowed (Section 2.3, pp. 10–11).
- **Large T, any N:**
  > "Our results on consistency are based on asymptotic theory which requires the time
  > dimension, T, to tend to infinity. Thus, our results will only be relevant for panel data
  > sets in which the time dimension is reasonably large (our Monte Carlo simulations suggest
  > that a value of T=20 or T=25 is the minimum)." (p. 3)
- **Why not time dummies or SUR.** Time dummies are right "only if one assumes that the
  contemporaneous correlations between any pair of cross-sectional units are equal, and the
  lagged cross-sectional correlations are zero" (p. 2). SUR/FGLS needs T ≫ (N+1)/2 (p. 2).
- **Kernel and bandwidth guidance:** Bartlett weights w(j,m) = 1 − j/(m+1), with m(T) = O(T^{1/3})
  (p. 8). The working paper gives a growth rate only: no constant, no data-driven rule, and no
  link to the forecast horizon.
- **Monte Carlo (Section 3, Table 1, p. 14):** the spatial correlation matrices are calibrated
  to AR(1) residuals of output growth for 20 US states and 24 OECD economies. At T = 25 and
  T = 50, OLS with time dummies and SUR have coverage "which never rise above .694 and .679
  respectively", while the HAC estimator has "coverage rates which range from .818 to .903"
  (p. 14). That is below 0.95 in finite samples, so DK bands are somewhat too narrow at T ≈ 25–50.

## Data

There is no empirical application. The Monte Carlo calibrates to annual gross state product for
20 US states (1963–1986) and OECD output growth (p. 14 and fn. 10).

## Results to reproduce

1. **Equivalence check (done).** On a simulated unbalanced panel (N = 25, T = 80, common factor in
   regressors and errors, about 10 % of rows dropped), our `driscoll_kraay` equals
   `statsmodels.stats.sandwich_covariance.cov_nw_groupsum(..., use_correction=False)` to a
   relative error below 1e-14 at bandwidths 0, 3 and 13 (run 2026-12-20, statsmodels 0.14.6;
   one-off check, not a committed test). Tolerance for a regression test: 1e-10.
2. **Coverage (to do).** Simulate a factor-correlated panel with T = 25 and T = 50. DK 90 % bands
   should cover clearly better than plain clustered-by-unit bands, and somewhat under 90 % at
   T = 25, in line with the paper's .818–.903 range for 95 % intervals.

## Reproduction notes

**Our implementation** (`panel_local_projections.driscoll_kraay`, called from `fit_lp` with
`bandwidth = h + 1`):
1. Within-transform y and X by country (`_within`). This matches DK fn. 5.
2. OLS on the demeaned data, residuals e.
3. H_t = Σ_i x_it e_it, summed (not averaged) over the countries observed in period t.
4. S = Σ_t H_t H_t′ + Σ_{l=1}^{m} (1 − l/(m+1)) (Γ_l + Γ_l′), where Γ_l = Σ_t H_t H_{t−l}′.
5. V = (X′X)⁻¹ S (X′X)⁻¹, using `pinv`.

**Does it match DK?** Yes on the estimator:
- *Kernel:* identical Bartlett weights, w(l, m) = 1 − l/(m+1).
- *Scaling:* DK average h_t over N and normalize by T and D_T = (NT)⁻¹ΣΣ x². Those factors
  cancel exactly: (1/T)·D̂⁻¹ Ŝ D̂⁻¹ = (X′X)⁻¹ [Σ_l w_l Σ_t H_t H_{t−l}′] (X′X)⁻¹ with H_t = N·h_t.
  So summing instead of averaging is not a discrepancy in a balanced panel. In an unbalanced
  panel, summing over the units present is the usual extension; statsmodels does the same, and
  our numerical check above used an unbalanced panel.

**Discrepancies and caveats** (our reading, not the paper's claims):
1. **No small-sample (degrees-of-freedom) scaling.** We apply no finite-sample factor. DK's
   theorem has none, so this matches the paper. Software differs, though: statsmodels offers
   `use_correction='hac'` (× n/(n−k)) or `'cluster'` (× G/(G−1) · (n−1)/(n−k), with G = number of
   periods), and its docstring says it was "Tested against STATA xtscc package, which uses no
   small sample correction". We have not checked xtscc ourselves. The factors are small for us:
   quarterly panel n ≈ 3,000, k = 8, G ≈ 100+ periods gives at most ~1.5 % on the variance (< 1 %
   on the SE). We also do not count the N country fixed effects in k; with N ≈ 29 that adds about
   1 % to the variance. **Net effect:** our t-stats could be overstated by about 1–2 % against a
   fully df-corrected version. That does not change any reported significance (e.g. MSV
   unemployment t = 3.64).
2. **Bandwidth rule is ours, not DK's.** DK require only m(T) = O(T^{1/3}). We set m = h + 1,
   following Jordà's (2005) horizon-growing Newey-West lag (fn. 12, p. 171) and the MA(h)
   structure of LP errors. At h = 12 on a quarterly panel with about 100–120 periods, m = 13 is
   well above T^{1/3} ≈ 5. That is fine asymptotically but leaves fewer effective observations
   for S, and Bartlett weights are well known to downweight the high-lag autocovariances an
   MA(12) has. The pooled n is large, but the effective sample for DK is T, not n. Treat |t| near
   1.65 at long horizons cautiously; DK's own Monte Carlo shows under-coverage at T = 25–50.
3. **Assumes consecutive periods.** `driscoll_kraay` lags the vector of *observed* unique periods
   (`np.unique(t)`). If a whole quarter (or year) had no observations, the lag-l products would
   pair periods that are not l apart. statsmodels documents the same requirement ("At least one
   observation per period is required"). This is harmless in our panels but worth an assertion.
4. **Small-T regimes.** The JST annual panel from 1950 has T ≈ 70 minus the horizon, so it is
   fine. Out-of-sample refits in `oos()` start from short pre-2006 windows; DK errors are not
   used for the OOS RMSEs, so there is no issue there.
5. **Version caveat.** Points 1–2 compare against the 1995 working paper. If the REStat version
   states a different bandwidth rate or adds a finite-sample adjustment, update this note.

## Relevance to credit / rates

Credit cycles are global: 2008 hit every country in our panel in the same quarters. Standard
errors that treat countries as independent, including MSV-style country clustering, overstate
precision whenever losses co-move across countries. DK standard errors are the honest version
for our cross-country loss responses (NPLs, unemployment, bankruptcies), and they need no
model of how the contagion works.

---

## Plain-English filing

**Core assumptions (in words).** Countries can be hit by the same shocks, at the same time or with
a lag, in any pattern you like. The only requirement is that the effect of a shock fades as time
passes, and you need a long enough time span (the paper says at least about 20–25 periods).

**Core modeling technique (in words).** Run the panel regression. For each period, add up
"regressor × residual" across all countries into one number per period. You now have a single
time series, so apply the usual Newey-West correction to it and plug that into the standard
sandwich formula.

**How to read the output.** DK standard errors are usually wider than naive ones when countries
move together, so a coefficient that stays significant under DK is robust to common global
shocks. They are still slightly too narrow in short panels.
