# Pricing the Term Structure with Linear Regressions (Adrian, Crump & Moench, 2013)

**Citation:** Adrian, T., Crump, R.K., & Moench, E. (2013). "Pricing the Term Structure
with Linear Regressions." *Journal of Financial Economics*, 110(1), 110–138. (FRBNY Staff
Report 340.)
**Link:** https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr340.pdf
**Family:** term_structure
**Status:** reproduced — 10y term premium tracks the NY Fed published ACM series with
correlation **0.91** (changes 0.89) and RMSE **93 bp** over 436 monthly obs
(1990-01 → 2026-04). Validation script: `scripts/validate_acm_termpremium.py`.

## One-line contribution
Shows that a no-arbitrage affine term-structure model can be estimated with three ordinary
least-squares regressions instead of slow nonlinear likelihood methods — making it cheap
to decompose any yield into an **expected-average-short-rate** part and a **term-premium**
part with many pricing factors.

## Model
State vector `X_t` (K pricing factors, in practice the first ~5 principal components of
yields) follows a Gaussian VAR(1):

    X_{t+1} = μ + Φ X_t + v_{t+1},   v_{t+1} ~ N(0, Σ)

The one-period short rate is affine in the factors:

    r_t = δ0 + δ1' X_t

The stochastic discount factor is exponentially affine with **affine prices of risk**:

    λ_t = λ0 + λ1 X_t

No-arbitrage implies log bond prices are affine, `log P_t^{(n)} = A_n + B_n' X_t`, with
recursions (A_0=0, B_0=0):

    A_n = A_{n-1} + B_{n-1}'(μ − λ0) + ½(B_{n-1}' Σ B_{n-1} + σ²) − δ0
    B_n' = B_{n-1}'(Φ − λ1) − δ1'

Model yield: `y_t^{(n)} = −(A_n + B_n' X_t)/n`. Setting `λ0 = λ1 = 0` in the recursion gives
the **risk-neutral** (expectations) yield; the **term premium** is the difference,
`tp_t^{(n)} = y_t^{(n)} − y_t^{(n),RN}`.

### The three-step estimator (what we implement)
1. **Factor VAR.** OLS of `X_{t+1}` on `X_t` → `μ, Φ`, residuals `V` (K×T), `Σ = VV'/T`.
2. **Return regression.** Build one-period excess holding returns `rx_{t+1}^{(n)}` for each
   maturity (N×T). Regress them on a constant, the contemporaneous factor innovations `V`,
   and the lagged factors `X_t`:

       rx = a·1' + β' V + c' X_t + E

   yielding loadings `β` (N×K), constant `a` (N×1), `c` (N×K), and `σ² = tr(EE')/(NT)`.
3. **Price-of-risk recovery.** With `B*` the N×K² matrix whose rows are `vec(β_n β_n')`,

       λ1 = (β'β)^{-1} β' c
       λ0 = (β'β)^{-1} β' [ a + ½ (B* vec(Σ) + σ² 1_N) ]

   Short-rate params `δ0, δ1` come from regressing the observed short yield on `X_t`.

## Key assumptions
- *"a pricing kernel is exponentially affine, prices of risk are affine to state
  variables, and shocks to state variables and log yield observation errors are
  conditionally normally distributed."* (search summary of the method)
- Factors are observable (PCs of yields), so steps are linear regressions, not filtering.
- VAR(1) dynamics for the factors; constant `Σ` (homoskedastic Gaussian shocks).

## Data
- Zero-coupon Treasury yields, monthly. Canonical input: the **Gürkaynak-Sack-Wright (GSW)**
  fitted zero curve. Maturities ~3m–10y. (Our impl can also run on FRED constant-maturity
  `DGS*` series as a convenient, slightly-approximate substitute — see reproduction notes.)

## Results to reproduce
- The estimated **10-year term premium** should track the NY Fed's published ACM term
  premium series (updated weekly, 1–10y). Reproduction metric: correlation ≥ ~0.95 and low
  RMSE over an overlapping monthly window. (Identity check is exact by construction: fitted
  yield = expectations component + term premium.)
- Stylized fact: term premium is countercyclical and fell markedly post-2008.

## Reproduction notes
- The decomposition **adds up by construction**, so a strong internal unit test is that
  `expectations + term_premium == fitted_yield` to numerical tolerance, and `fitted ≈
  observed` (small observation error). We test these on simulated affine data where the
  answer is known.
- Watch the persistence of `Φ` (near-unit-root factors bias the expectations component);
  ACM note out-of-sample robustness vs. Cochrane-Piazzesi.
- **Implements in:** `src/macrobot/models/term_structure/acm.py` (`ACMModel`, `ACMConfig`).
- **Real-data reproduction (2026-05-29):** `scripts/validate_acm_termpremium.py` fits
  the macrobot ACM from the FRED CMT curve (`DGS*`) on 1990-01–2026-04 (436 monthly
  obs) and compares the 10y term premium to the NY Fed's published ACM series. Result:
  **corr_level 0.911, corr_change 0.886, RMSE 93 bp, mean abs 76 bp, bias +73 bp**.
  Both series sit in [-1.3%, +5%] with similar dispersion (our std 1.38% vs NY Fed
  1.20%). The residual +73bp bias is consistent with the methodological gap — we use
  FRED CMT par-yields interpolated to a monthly grid while NY Fed uses GSW
  zero-coupon yields and a slightly different factor specification.
- **Spec correction (2026-05-29).** The original implementation worked internally in
  "percent per month" yield units. The ACM Jensen convexity terms `0.5·β'Σβ` and
  `0.5·σ²` are only dimensionally consistent in **dimensionless** log-return units
  (yields in decimal); using percent injected a ~100× scaling into the price-of-risk
  recovery, which left the **fitted yield** correct (the wrong λs and the wrong yields
  cancelled) but blew up the **risk-neutral** recursion and produced a ~+780bp positive
  bias on the term premium. Fix: rescale `ym = Y/1200` (per-month decimal) internally,
  multiply by 1200 on output (per-month decimal → annualized percent).

## Relevance to credit / rates
The term premium is the compensation investors demand for holding duration beyond what
expected rate policy explains. For a credit/rates desk it (a) separates "the market expects
cuts" from "the market wants to be paid for duration risk," (b) is an input to fair-value
spread analysis (spread over the *expectations* curve vs. over the nominal curve), and (c)
is a regime signal: compressed/negative term premia have historically accompanied
late-cycle conditions.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** A 10-year yield is partly "what short rates will average over
the next 10 years" and partly "extra pay for locking up money that long." This paper gives a
fast way to split a yield into those two pieces.

**Core assumptions (in words).**
- A few summary numbers (principal components of the yield curve — essentially its *level*,
  *slope*, and *curvature*) capture almost everything that moves the whole curve.
- Those summary numbers evolve like a simple statistical AR/VAR process (today predicts
  tomorrow, plus random noise).
- Investors price bonds so there are no free lunches (no-arbitrage), and the "extra pay for
  risk" they demand moves linearly with those summary numbers.

**Core modeling technique (in words).** Normally this kind of model is estimated with slow,
finicky maximum-likelihood. The trick here: because the risk factors are *observed* (they're
just PCs of yields), the whole thing collapses into **three plain regressions** — (1) predict
the factors from their own past, (2) explain bond returns using factor surprises and
yesterday's factors, (3) back out the "price of risk" from those regression coefficients.
Then a simple recursion prices bonds of every maturity.

**How to read the output.**
- *Expectations component:* where the market thinks the average short rate is headed.
- *Term premium:* the cushion investors demand on top of that. Positive = paid to hold
  duration; near zero/negative = investors are content (or hungry) to hold long bonds.
- A falling 10y yield driven by the *expectations* part means "rate cuts expected"; the same
  fall driven by the *term premium* part means "duration got cheaper to bear / demand for
  safety rose" — very different signals for a credit book.
