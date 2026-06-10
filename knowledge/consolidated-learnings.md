# Consolidated Learnings

> **What this is.** A running, plain-English (bachelor's-econ readable) filing that
> consolidates what we've learned across every paper in `knowledge/papers/`. Each run of
> `/add-paper` appends or updates that paper's **filing entry** below and revisits the
> cross-cutting synthesis. The goal: one place to see *core assumptions*, *core modeling
> techniques*, and *output interpretations* across the whole knowledge base, without
> re-reading every note.

_Last updated: 2026-05-29 · Papers filed: 4_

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
- **Family:** term_structure · **Note:** `papers/diebold-li-2006.md` · **Status:** summarized
- **Core assumptions:** three factors (level, slope, curvature) with fixed-shape loadings
  (λ=0.0609) describe the curve; factors are persistent and AR-forecastable.
- **Core technique:** per-period OLS for the three factors, then AR(1) forecasts of each
  factor plugged back into the Nelson-Siegel formula to forecast the whole curve.
- **Output interpretation:** level ≈ long rate; slope (steep vs. inverted) is a growth/
  recession signal; curvature tracks the policy cycle. Headline value: 6–12m curve forecasts
  that beat a random walk. Use as a cross-check on ACM's fitted curve.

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

## 3. Open questions / candidates for deeper work
- Reconcile ACM's no-arbitrage fitted curve with Diebold-Li's descriptive fit on the same
  sample (should largely agree).
- Public-data path to a buildable EBP (aggregate OAS minus a default-risk proxy) vs. using
  the published Fed series as ground truth.
- Lower-bound regimes: add a shadow-rate variant (Wu-Xia / Krippner) before trusting ACM's
  expectations component across 2009–2015 and 2020–2021.
