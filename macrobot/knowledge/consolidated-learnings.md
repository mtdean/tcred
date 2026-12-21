# Consolidated Learnings

> **What this is.** A running, plain-English (bachelor's-econ readable) filing that
> consolidates what we've learned across every paper in `knowledge/papers/`. Each run of
> `/add-paper` appends or updates that paper's **filing entry** below and revisits the
> cross-cutting synthesis. The goal: one place to see *core assumptions*, *core modeling
> techniques*, and *output interpretations* across the whole knowledge base, without
> re-reading every note.

_Last updated: 2026-06-10 · Papers filed: 15_

---

## 1. Cross-cutting synthesis

### Themes in core assumptions
- **Few factors run the show.** Both term-structure papers assume a handful of factors
  (level/slope/curvature, or their principal-component cousins) explain almost all yield
  movement. The credit paper makes the analogous move: one default-risk factor plus a
  residual explains spreads.
- **Linear, stable relationships.** Every model buys tractability by assuming the key
  relationships are linear and reasonably stable (affine prices of risk in ACM; fixed
  Nelson-Siegel loadings in Diebold-Li; a stable default-risk→spread map in GZ).
- **Separate "fundamentals" from "premium."** The recurring intellectual move is to split an
  observed price into an *expectations/fundamentals* part and a *risk-premium/appetite* part
  — term premium (ACM) and excess bond premium (GZ) are the same idea in two markets.

### Themes in modeling techniques
- **Turn hard estimation into regressions.** ACM replaces nonlinear likelihood with three
  OLS steps; Diebold-Li replaces a nonlinear curve fit with a per-period linear regression
  (by fixing λ); GZ uses a panel regression. Regressions are fast, transparent, reproducible.
- **Factors first, dynamics second.** Extract interpretable factors, *then* model their
  time-series dynamics with a simple VAR/AR. Forecasting the curve = forecasting the factors.
- **No-arbitrage vs. descriptive.** ACM imposes no-arbitrage (structural, lets you decompose
  expectations vs. premium); Diebold-Li is descriptive (great forecasts, no decomposition).
  Use the descriptive model as a cross-check on the structural one.
- **State space turns data problems into modeling non-problems.** BM2014's move — treat
  missing observations (late releases, quarterly series, short histories) as rows simply
  absent from the measurement equation, and let the Kalman smoother + EM do ML estimation
  anyway — generalizes: ragged edges and mixed frequencies stop being preprocessing
  headaches and become part of the model's contract. Real-time usability is an estimation
  property, not a data-cleaning property.

### Themes in output interpretation
- **Decompositions are the product.** The valuable output isn't the fitted yield/spread — it's
  the *split*: expectations vs. term premium, default risk vs. excess bond premium. That split
  is what changes a credit/rates decision.
- **Premium components are leading signals.** A rising excess bond premium leads recessions;
  a compressed term premium flags late-cycle duration conditions. Watch the premium, not just
  the level.
- **Same fall, different meaning.** A yield or spread can move for "expectations" reasons or
  "premium" reasons, and the implication for a credit book is opposite. Always ask *which
  component moved*.
- **Independent channels, ensembled.** The recession read now comes from four
  methodologically independent markets — curve slope (Estrella-Mishkin), corporate spreads
  (GZ-EBP), the labor market (Sahm), broad financial conditions (NFCI). Agreement is the
  high-confidence call; *disagreement* is itself the signal (e.g., rates and credit pricing
  a recession the labor market hasn't yet shown).

---

## 2. Filing entries (per paper)

### Adrian, Crump & Moench (2013) — ACM affine term-structure model
- **Family:** term_structure · **Note:** `papers/adrian-crump-moench-2013.md` · **Status:** implemented
  (`models/term_structure/acm.py`, `scripts/validate_acm_termpremium.py`)
- **Core assumptions:** a few PCs of the curve are the risk factors; they follow a Gaussian
  VAR(1); no-arbitrage holds; the price investors demand for risk moves linearly with the
  factors.
- **Core technique:** three OLS regressions (factor VAR → bond-return regression → back out
  prices of risk), then an affine recursion prices every maturity. Setting risk prices to
  zero gives the "expectations" curve.
- **Output interpretation:** any yield = expected-average-short-rate + **term premium**. The
  term premium is the pay for bearing duration; falling/negative premia are a late-cycle
  signal and a key input to fair-value spread work.

### Gilchrist & Zakrajšek (2012) — Excess Bond Premium
- **Family:** credit · **Note:** `papers/gilchrist-zakrajsek-2012.md` · **Status:** implemented
  (recession-risk probit; `models/credit/ebp.py`, `scripts/validate_ebp.py`)
- **Core assumptions:** distance-to-default captures true firm default risk; the spread left
  over after removing default risk reflects credit-supply / risk appetite, not fundamentals.
- **Core technique:** build a clean per-bond spread over a synthetic Treasury; regress spreads
  on default risk + bond features; the average leftover residual is the **EBP**; use it in a
  recession probit.
- **Output interpretation:** GZ spread (overall credit gauge), default component (deserved),
  and **EBP** (fear/appetite). A jumping EBP warns of credit rationing and recessions — the
  most decision-relevant macro-credit signal for this desk.

### Diebold & Li (2006) — Dynamic Nelson-Siegel
- **Family:** term_structure · **Note:** `papers/diebold-li-2006.md` · **Status:** implemented
  (`models/term_structure/dns.py`)
- **Core assumptions:** three factors (level, slope, curvature) with fixed-shape loadings
  (λ=0.0609) describe the curve; factors are persistent and AR-forecastable.
- **Core technique:** per-period OLS for the three factors, then AR(1) forecasts of each
  factor plugged back into the Nelson-Siegel formula to forecast the whole curve.
- **Output interpretation:** level ≈ long rate; slope (steep vs. inverted) is a growth/
  recession signal; curvature tracks the policy cycle. Headline value: 6–12m curve forecasts
  that beat a random walk. Use as a cross-check on ACM's fitted curve.

> Synthesis note: the cross-check is now verified — on FRED CMT 1990-2026, DNS's fitted 10y
> agrees with ACM's at correlation 0.9996 (5 bp in-sample RMSE); two methodologically
> different curve models converging is the confidence check on both.

---

### Smets & Wouters (2007) — medium-scale New Keynesian DSGE
- **Family:** dsge · **Note:** `papers/smets-wouters-2007.md` · **Status:** implemented
  (solver + IRFs + Kalman likelihood; `models/dsge/smets_wouters.py`, `scripts/estimate_sw.py`)
- **Core assumptions:** sticky prices/wages with indexation, habits, investment adjustment
  costs, variable utilization, fixed costs; inertial Taylor rule; 7 structural shocks.
- **Core technique:** log-linearize the equilibrium, solve the forward-looking system for a
  recursive law of motion (`y_t = P y_{t-1} + Q ε_t`), match 7 observables via the Kalman
  filter, estimate by Bayesian MCMC (priors + RWMH).
- **Output interpretation:** IRFs (hump-shaped output response to a monetary tightening),
  shock/variance decompositions ("demand- vs. supply-driven"), and coherent scenario paths —
  the structural *why* behind the ACM term-premium and GZ excess-bond-premium *what*.

> Synthesis note: SW completes the trio — ACM and GZ are reduced-form *decompositions* of
> observed prices; SW is the *structural* model that lets a stress scenario be written as a
> mix of named shocks and propagated to rates/credit/output with internal consistency.

---

### Bańbura & Modugno (2014) — EM estimation of factor models with arbitrary missing data
- **Family:** nowcasting · **Note:** `papers/banbura-modugno-2014.md` · **Status:** summarized
  (build target: `models/nowcasting/mf_dfm.py` — mixed-frequency ragged-edge EM-DFM)
- **Core assumptions:** a few common factors drive a large indicator panel; per-series
  leftovers are mutually unrelated noise; factors follow a stable VAR; "missing" is a
  property of the data pattern, not the model — late releases, quarterly series (a known
  [1,2,3,2,1] weighting of unobserved monthly growth), and short histories all just mean
  "no measurement that period."
- **Core technique:** EM — alternate (1) a Kalman smoother that estimates the factors
  using only the observations that exist at each date, and (2) regression updates of the
  loadings/dynamics in which a 0/1 selection matrix switches off missing entries. ML
  quality without imputing or truncating anything.
- **Output interpretation:** a release-by-release-refreshed nowcast of GDP (and any panel
  variable) plus t+1/t+2 extensions; each *revision* decomposes exactly into per-release
  "news" (print minus model expectation) × an informativeness weight — read the level for
  where the economy is, the news-attributed revisions for what just changed and why.

> Synthesis note: BM2014 is the *data-pulse* layer the rest of the suite was missing —
> ACM/GZ/SW (and the ensemble views) consume current-quarter macro states; this model
> keeps those states honest between official releases, and its news decomposition is the
> formal version of "the desk's data-surprise" logic.

---

### Adrian, Boyarchenko & Giannone (2019) — Vulnerable Growth / GDP-at-Risk
- **Family:** credit · **Note:** `papers/adrian-boyarchenko-giannone-2019.md` · **Status:** summarized
  (build target: `models/credit/gdp_at_risk.py`)
- **Core assumptions:** the whole distribution of future growth — not just its mean —
  shifts with financial conditions; each percentile gets its own linear relationship.
  Empirically the bad-case (5th percentile) line is steep while the good-case (95th) is
  flat: downside risk moves, upside is capped.
- **Core technique:** quantile regression (asymmetric absolute-error loss, one fit per
  percentile) of 1q/4q-ahead average GDP growth on NFCI + current conditions; optional
  skew-t smoothing turns five quantiles into a full density.
- **Output interpretation:** read the conditional 5th percentile as "GDP-at-Risk" — the
  1-in-20 bad year implied by today's financial conditions. A falling Q05 with a stable
  median *is* rising downside risk and leads credit losses; movement in Q95 is noise.

> Synthesis note: complements the recession-probability ensemble (event likelihood) with
> *severity* — and formalizes the desk intuition that credit downside is convex in
> financial conditions while upside is bounded.

---

### Ang & Piazzesi (2003) — macro-finance affine term structure
- **Family:** term_structure · **Note:** `papers/ang-piazzesi-2003.md` · **Status:** implemented
  (`models/term_structure/ang_piazzesi.py`)
- **Core assumptions:** the curve is driven jointly by *observed* macro factors (CPI
  inflation, IP growth) and latent yield PCs; the mixed state follows a Gaussian VAR(1);
  no-arbitrage with affine risk prices ties macro shocks consistently to every maturity.
- **Core technique:** the ACM three-step OLS estimator run on the macro-augmented state
  (standardize macro series + extract yield PCs → VAR(1) by OLS → excess-return regression
  for prices of risk), then the affine recursion prices the curve.
- **Output interpretation:** same expected-rate vs. term-premium split as ACM, but anchored
  to current inflation/activity, plus a **macro variance share** ("how much of the 10y move
  is macro vs. pure-yield dynamics"). The right rates model when a stress scenario pins a
  macro path (CCAR-style); divergence of AP vs. ACM expected rates is itself a signal.

---

### Abrahams, Adrian, Crump & Moench (2016) — real vs. nominal yield decomposition
- **Family:** term_structure · **Note:** `papers/abrahams-adrian-crump-moench-2016.md` ·
  **Status:** implemented (MVP; `models/term_structure/breakeven.py`)
- **Core assumptions:** nominal and TIPS curves are priced off the same factors under
  no-arbitrage; adding realized CPI as a third measurement is what identifies expected
  inflation separately from the inflation risk premium. (MVP shortcut: trust an external
  expected-inflation series instead of the joint estimation.)
- **Core technique:** full paper = joint ACM-style affine estimation on nominal + TIPS +
  CPI. Our MVP: IRP = FRED breakeven (`T5YIE`/`T10YIE`) minus Cleveland Fed expected
  inflation (`EXPINF5YR`/`EXPINF10YR`); the identity sums back exactly by construction.
- **Output interpretation:** the nominal 10y splits four ways — real expectations + real
  term premium + expected inflation + **IRP**. Wide IRP = TIPS rich vs. nominals; IRP went
  negative in the GFC (deflation fear) and spiked in the post-pandemic inflation surge.

---

### Litterman (1986) — Minnesota-prior Bayesian VAR
- **Family:** macro · **Note:** `papers/litterman-1986-bvar-minnesota.md` · **Status:**
  implemented (`models/macro/bvar.py`)
- **Core assumptions:** a linear Gaussian VAR captures macro comovement, but unrestricted
  OLS overfits badly; the prior "each series ≈ a random walk, cross-effects ≈ 0, nearer
  lags matter more" should shrink the coefficients toward something forecastable.
- **Core technique:** encode the Minnesota prior as dummy-observation rows stacked on top
  of the real data, so the posterior mean is literally OLS on the augmented sample
  (closed-form conjugate, no MCMC); iterate forward for forecasts with ±1.96σ bands.
- **Output interpretation:** density forecasts for a 6-variable panel (GDP growth, CPI,
  ΔUNRATE, ΔFFR, Δ10y, ΔBAA) — the reduced-form cross-check on SW's structural forecast.
  Agreement = confidence; divergence = model-risk signal. Cheap enough to refit weekly.

---

### Sahm (2019) — unemployment-rate recession trigger
- **Family:** credit · **Note:** `papers/sahm-2019-rule.md` · **Status:** implemented
  (`models/credit/sahm.py`)
- **Core assumptions:** every US recession since 1949 features unemployment rising fast
  off a low; the labor market does not drift 0.5pp above its prior-year low without a
  recession — so a fixed threshold works with no parameters to estimate.
- **Core technique:** pure computation on `UNRATE`: 3-month moving average minus its
  rolling 12-month minimum; the rule fires when the gap exceeds 0.50pp.
- **Output interpretation:** trigger = 1 says "in or entering recession" (historically
  fires 0-3 months after the NBER peak, no false positives); the continuous gap is the
  early warning — watch it climb toward 0.50. Real-data AUC ≈ 0.90, among the best
  single-variable recession signals. The labor-market leg of the recession ensemble.

---

### Estrella & Mishkin (1998) — yield-curve recession probit
- **Family:** credit · **Note:** `papers/estrella-mishkin-1998.md` · **Status:** implemented
  (`models/credit/yield_curve_probit.py`)
- **Core assumptions:** the long end of the curve embeds expected future short rates, so an
  inverted 10y−3m slope means the market expects cuts — i.e., a downturn; the slope alone
  is the most robust spec (adding predictors tends to overfit out-of-sample).
- **Core technique:** build a forward label "NBER recession within 12 months" (`USREC`),
  then maximum-likelihood probit of that label on the `T10Y3M` slope (Newton-Raphson —
  the same probit routine the EBP model uses). Slope coefficient ≈ −0.7 to −1.0.
- **Output interpretation:** slope reading → recession probability: ~30% at inversion
  (slope = 0), ~60% at −1pp, ~85% at −2pp; AUC 0.85-0.90 at the 12-month horizon. The
  rates-market leg of the recession ensemble, leading recessions by ~12 months.

---

### Brave & Butters (2011) — National Financial Conditions Index
- **Family:** credit · **Note:** `papers/brave-butters-2011-nfci.md` · **Status:** implemented
  (`models/credit/nfci.py`)
- **Core assumptions:** ~105 financial indicators (money-market spreads, equity vol, credit
  spreads, leverage, delinquencies) share one dominant common factor best read as overall
  "financial-conditions tightness"; z-scoring it (mean 0, std 1 by construction) makes
  regime thresholds comparable across decades.
- **Core technique:** the Chicago Fed extracts the factor with a dynamic factor model and
  publishes it weekly (`NFCI`); we consume the published series and add (1) five regime
  buckets at the ±0.5/±1.0 z-thresholds and (2) a one-variable recession probit on top.
- **Output interpretation:** NFCI > +1 = stressed (GFC peaked ~+4.5σ, COVID ~+8σ); < −1 =
  very easy. Subindices (`NFCIRISK`, `NFCICREDIT`, `NFCILEVERAGE`) say *which flavor* of
  stress is moving. The 4th independent leg of the recession ensemble (AUC ≈ 0.85 at 12m).

---

### Wu & Xia (2016) — shadow federal funds rate
- **Family:** term_structure · **Note:** `papers/wu-xia-2016-shadow-rate.md` · **Status:**
  implemented (`models/term_structure/shadow_rate.py`)
- **Core assumptions:** even with the funds rate pinned at zero, the rest of the curve
  reveals the *effective* policy stance; the observed short rate is `max(0, shadow rate)`,
  where the shadow rate is affine in three yield factors (ACM's setup plus the floor).
- **Core technique:** shadow-rate term-structure model made estimable by Wu-Xia's
  closed-form forward-rate approximation + extended Kalman filter; we consume the Atlanta
  Fed's published estimate (`WUXIASHADOWRATE`) and add a 5-bucket stance classifier and a
  shadow-vs-FFR "implicit easing" gap.
- **Output interpretation:** off the ELB, shadow ≈ FFR (corr ~0.99) and the *gap* measures
  QE/QT stance beyond the rate itself; at the ELB the shadow rate (≈ −3% at the 2014 QE3
  peak) is the only meaningful policy-stance number for Taylor-rule and stress work.

---

### Bharath & Shumway (2008) — naive Merton distance to default
- **Family:** credit · **Note:** `papers/bharath-shumway-2008.md` · **Status:** implemented
  (`models/credit/distance_to_default.py`)
- **Core assumptions:** equity is a call option on firm assets struck at debt face value
  (Merton 1974) — but no option-pricing solve is needed: asset value ≈ equity + debt,
  asset vol ≈ a weighted blend of equity vol and a debt-vol heuristic (0.05 + 0.25·σ_E),
  default boundary ≈ short-term debt + half of long-term debt.
- **Core technique:** closed-form per firm: DD = [ln(V/F) + (μ − σ²/2)·T] / (σ√T) at a
  1-year horizon, EDF = N(−DD). No iteration, so it runs at portfolio scale — and ranks
  bankruptcies as well as the full iterative Merton solve (~74% AUC in the paper's race).
- **Output interpretation:** DD = "how many σ above default" (>3 comfortable, <1 watchlist,
  <0 trouble); EDF = 1-year default probability (>5% = stressed name). The cross-sectional
  *ranking* is the product — the single-name complement to the aggregate EBP regime read.

---

### Stock & Watson (2002) — diffusion-index (PCA factor) forecasting
- **Family:** nowcasting · **Note:** `papers/stock-watson-2002.md` · **Status:** implemented
  (`models/nowcasting/dfm.py`)
- **Core assumptions:** a handful of latent factors drive the comovement of a large macro
  panel; series-specific leftovers are weakly correlated noise (so principal components
  consistently recover the factors); GDP/inflation relate linearly to the factors.
- **Core technique:** standardize the panel, extract factors by SVD/principal components,
  fit a VAR(1) to the factors, then a one-line OLS "bridge equation" of the target on the
  factors; the nowcast is the bridge evaluated at the latest factor reading.
- **Output interpretation:** F1 = real activity, F2 = prices, F3 = monetary — "the activity
  factor is at −2σ" is a sharper state input than 12 raw series. On our 12-series FRED
  panel, 3 factors explain 73% of variance and the GDP bridge fits R² = 0.88. The static-PCA
  ancestor of BM2014's EM estimator (which adds mixed frequency + ragged edges on top).

## 3. Open questions / candidates for deeper work
- ~~Filing backfill~~ — done 2026-06-10: all 15 notes have condensed entries.
- ABG skew-t smoothing + downside entropy (full density, not just quantiles).
- ~~BM2014 news decomposition~~ — done 2026-06-10: `MixedFrequencyDFM.news()` + automatic
  vintage persistence in `update_forecasts`.
- Reconcile ACM's no-arbitrage fitted curve with Diebold-Li's descriptive fit on the same
  sample (should largely agree).
- Public-data path to a buildable EBP (aggregate OAS minus a default-risk proxy) vs. using
  the published Fed series as ground truth.
- ~~Lower-bound regimes / shadow rate~~ — done: `wu_xia_shadow_rate` model (FFR-identity
  fallback above the ELB after the FRED series was pulled).
