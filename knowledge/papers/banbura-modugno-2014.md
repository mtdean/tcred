# Maximum Likelihood Estimation of Factor Models on Datasets with Arbitrary Pattern of Missing Data (Bańbura & Modugno, 2014)

**Citation:** Bańbura, M., & Modugno, M. (2014). "Maximum Likelihood Estimation of Factor Models on Datasets with Arbitrary Pattern of Missing Data." *Journal of Applied Econometrics*, 29(1), 133–160. (Working paper: ECB WP No. 1189, May 2010.)
**Link:** https://doi.org/10.1002/jae.2306 · WP: https://www.ecb.europa.eu/pub/pdf/scpwps/ecbwp1189.pdf
**Family:** nowcasting
**Status:** summarized → target of `models/nowcasting/mf_dfm.py` (mixed-frequency EM-DFM)

## One-line contribution

Makes maximum-likelihood (EM) estimation of dynamic factor models work with an
*arbitrary* pattern of missing data — ragged edges from non-synchronous releases,
mixed monthly/quarterly frequencies, and short-history series — turning the DFM into a
practical real-time nowcasting engine that updates with every data release and whose
forecast revisions decompose exactly into the "news" in each release.

## Model

Standardized data `y_t` (n×1, mean 0, variance 1) admits a factor representation:

> "yt = Λ ft + ϵt, (1) where ft is a r × 1 vector of (unobserved) common factors and
> ϵt = [ϵ1,t, ϵ2,t, ..., ϵn,t]′ is the idiosyncratic component, uncorrelated with ft at
> all leads and lags."

Factor dynamics are a VAR(p):

> "ft = A1 ft−1 + A2 ft−2 + ··· + Ap ft−p + ut, ut ∼ i.i.d. N(0, Q), (2)"

Idiosyncratic component: either serially uncorrelated (`R` diagonal) or AR(1)
(`ϵ_{i,t} = α_i ϵ_{i,t−1} + e_{i,t}`), the latter handled by augmenting the state
vector with the idiosyncratic components.

**Estimation (EM with missing data).** With latent factors the likelihood has no
closed-form maximizer; EM iterates an E-step (Kalman smoother under parameters θ(j)
yields `E[f_t|Ω_T]`, `E[f_t f_t'|Ω_T]`, `E[f_t f_{t−1}'|Ω_T]`) and an M-step that is a
pair of multivariate regressions on smoothed moments. The paper's core trick is the
**selection matrix** `W_t` (diagonal, 1 if `y_{i,t}` observed, 0 if missing) in the
M-step updates (their eqs. (11)–(12)):

vec(Λ(j+1)) = ( Σ_t E[f_t f_t'|Ω_T] ⊗ W_t )⁻¹ vec( Σ_t W_t y_t E[f_t'|Ω_T] )

> "Intuitively, Wt works as a selection matrix, so that only the available data are
> used in the calculations."

In the Kalman filter itself, missing observations are handled by dropping (equivalently
infinitely down-weighting) the corresponding rows of the observation equation at each t.

**Mixed frequency (Mariano–Murasawa).** The model frequency is monthly; each quarterly
variable becomes a *partially observed* monthly series assigned to the third month of
the quarter:

> "¯yQ1,t = log(GDPt) − log(GDPt−3), t = 3, 6, 9, ...; missing, otherwise"

and the observed 3m-on-3m growth is tied to the unobserved month-on-month growth via

> "¯yQ1,t = (1 + L + L²)² yQ1,t = yQ1,t + 2 yQ1,t−1 + 3 yQ1,t−2 + 2 yQ1,t−3 + yQ1,t−4, (19)"

so the quarterly row loads factors and 4 lags with **restricted weights
[1, 2, 3, 2, 1]**: `¯Λ1,Q = [Λ1,Q 2Λ1,Q 3Λ1,Q 2Λ1,Q Λ1,Q]`.

**News decomposition.** The revision of any forecast between two data vintages
Ω_v ⊂ Ω_{v+1} is exactly a weighted sum of the *news* (data minus its model
expectation) in the release (their eq. (17)):

> "E[yk,tk|Ωv+1] − E[yk,tk|Ωv] = Bv+1 Iv+1 = Σ_j bv+1,j ( yij,tj − E[yij,tj|Ωv] )"

> "In other words, the revision can be decomposed as a weighted average of the news in
> the latest release."

This is what lets a desk say *which* release moved the nowcast and by how much.

## Key assumptions

- **Exact factor structure (for estimation):** "It is assumed that ϵt is normally
  distributed and cross-sectionally uncorrelated, i.e. yt follows an exact factor
  model." Robustness: QML results (Doz-Giannone-Reichlin 2012) mean mild
  cross/serial correlation doesn't break factor-space consistency — the Monte Carlo
  confirms the procedure works when the DGP is approximate (τ > 0).
- **Stationarity + standardization:** `y_t` is "a stationary n-dimensional vector
  process standardised to mean 0 and unit variance" — FRED-MD-style tcodes + z-scoring
  are a prerequisite.
- **Factor VAR is stable**, shocks Gaussian.
- **Identification:** likelihood invariant to invertible rotations of factors; "for
  forecasting applications, this lack of identifiability is not an issue, as one is
  interested in the space spanned by the factors and not in the factors themselves."
- **Idiosyncratic AR(1) is optional for factor estimation:** "if we are only
  interested in estimating the factors we do not win much by accounting for the serial
  correlation in the idiosyncratic component (as long as it is not too strong)."
- **Quarterly aggregation approximation** (Mariano-Murasawa eq. 19) treats the
  quarterly log-difference as a [1,2,3,2,1]-weighted sum of monthly log-differences —
  an approximation, exact only for flows in levels.

## Data

Empirical application: euro-area GDP nowcasting/backdating on three panel sizes —
**Small (14 series)**: "industrial production, orders, retail sales, unemployment,
European Commission Economic Sentiment Indicator, Purchasing Manager Index, GDP or
employment … ﬁnancial series such as stock prices index or prices of raw materials";
**Medium (46 series)**; **Large (101 series)**. Monthly + quarterly mix; dailies
averaged to monthly; vintage as of 2009-10-15; recursive pseudo-real-time evaluation
replicating mid-month availability (IP lags 2 months, surveys 1 month).

For `macrobot`: US analogue panel from FRED — monthly indicators (INDPRO, PAYEMS,
UNRATE, CPIAUCSL, RSAFS, HOUST, AWHMAN, T10Y3M/financials …) + quarterly GDPC1,
FRED-MD tcodes, standardized.

## Results to reproduce

Monte Carlo (their §3, DGP from Doz-Giannone-Reichlin): factors from a VAR(1) with
`A = ρI`, loadings `Λ_ij ~ N(0,1)`, idiosyncratic noise with signal share
`β_i ~ U[0.1, 0.9]`; data points removed at random. Precision measured by **trace R²**
of estimated on true factors:

> "Trace( F′ F̂ (F̂′F̂)⁻¹ F̂′F ) / Trace( F′F )"

**Table 1 targets (r = 1, ρ = 0.7, α = τ = 0, s = 0, BM approach):**

| n | T | 0% missing | 10% | 25% | 40% |
|---|---|-----------|-----|-----|-----|
| 25 | 100 | 0.92 | 0.92 | 0.92 | 0.91 |
| 50 | 100 | 0.94 | 0.93 | 0.93 | 0.93 |
| 100 | 100 | 0.94 | 0.94 | 0.94 | 0.94 |

Our reproduction test: simulate their DGP at `r=1, n=50, T=100`, remove 25% of points
at random, run EM + smoother, assert **trace R² ≥ 0.88** (Table 1 value 0.93 minus a
0.05 finite-replication tolerance; theirs is a 500-replication average, our test uses a
handful of seeds). Secondary stylized fact: trace R² degrades only mildly from 0% to
40% missing ("the losses are not that large, especially for n ≥ 50").

## Reproduction notes

- E-step needs a Kalman **smoother** that skips missing rows per period (select rows of
  Λ and R where W_t = 1). M-step uses eqs. (11)–(12) with the W_t weighting; without
  missing data they collapse to standard Watson-Engle regressions on smoothed moments.
- Initialize EM from PCA on a complete-cased / interpolated panel (standard practice;
  DGR 2012 shows PCA is already consistent — EM refines it).
- Convergence: relative log-likelihood change < 1e-4 (paper uses similar); cap
  iterations (~50–100) for runtime.
- Quarterly GDP: either full MM state augmentation (5 factor lags + restricted
  loadings, eq. 19) or a v1 **bridge**: estimate monthly factors by EM on the monthly
  panel (ragged edge handled natively), aggregate smoothed factors to quarterly, OLS
  bridge to GDP growth — keeps the BM ragged-edge machinery while deferring the
  restricted-loading M-step. Module: `src/macrobot/models/nowcasting/mf_dfm.py`.
- The news decomposition (eq. 17) is the natural second increment: store
  `E[y|Ω_v]` per vintage and difference.

## Relevance to credit / rates

This is the engine that makes the rest of the suite *react at release speed*. The
user's standing requirement — nowcasts of GDP/inflation/unemployment that update the
moment INDPRO/PAYEMS/CPI print, not six weeks later when GDP does — is exactly the
ragged-edge problem this paper solves ("nowcasting … is a relevant exercise since,
while [GDP] is the main indicator of the state of the economy, it is released with a
substantial delay"). Its outputs feed: (a) the gdp_growth/inflation ensemble concepts
at horizon 0/t+1/t+2; (b) current-quarter inputs for the structural models; (c) via
the news decomposition, an attribution of *why* the nowcast moved — the same logic a
rates desk applies to data-surprise trading.

---

## Plain-English filing

**Core assumptions (in words).** A large panel of macro indicators all move together
because a few common forces (factors) drive them; what's left over per series is its
own noise, unrelated across series. Those common forces evolve smoothly over time (a
simple autoregressive law). Series can be missing whenever — late releases, quarterly
frequency, short histories — without changing the model itself: missing just means "no
measurement that month." A quarterly growth number is treated as a known weighted
average of the unobserved monthly growth numbers inside it.

**Core modeling technique (in words).** You can't run a regression when both the
factors and chunks of the data are unobserved, so the model is estimated by
alternating two steps: (1) given current parameter guesses, run a Kalman smoother —
a recursive averaging machine — through time to produce the best guess of the factors
*using only the data that exist at each date*; (2) given those factor guesses,
re-estimate the loadings and dynamics by regressions in which a 0/1 "selection"
weight simply switches off the missing observations. Repeat until nothing changes.
The result is maximum-likelihood quality estimates that never required filling in or
throwing away data.

**How to read the output.** The headline output is a nowcast — e.g. "current-quarter
GDP growth is running at 0.5%" — that is refreshed every time any indicator prints,
plus short-horizon extensions (next quarter, the one after). Two readings matter:
the *level* (is the economy above or below trend right now) and the *revision* (did
today's releases move the nowcast up or down). The revision decomposes exactly into
per-release "news" — actual print minus what the model expected — times a weight
reflecting how informative that series is. A nowcast that keeps getting revised down
on real-activity news is the earliest broad-based warning a credit desk gets; it
typically leads the GDP print by one to two months.
