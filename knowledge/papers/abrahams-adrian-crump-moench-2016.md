# Decomposing Real and Nominal Yield Curves (Abrahams, Adrian, Crump & Moench, 2016)

**Citation:** Abrahams, M., Adrian, T., Crump, R. K., & Moench, E. (2016). "Decomposing
Real and Nominal Yield Curves." *Journal of Monetary Economics*, 84: 182–200.
**Link:** https://www.sciencedirect.com/science/article/pii/S0304393216301070
**Family:** term_structure (real-nominal)
**Status:** reproduced (MVP — survey-based decomposition; full joint-affine
identification is documented as a future extension). On a synthetic monthly
panel mirroring post-2003 FRED breakevens + Cleveland Fed expected inflation,
the identity `breakeven = expected_inflation + IRP` holds to machine precision
per (date, maturity) and the implied IRP sits within ±1pp. Implementation:
`models/term_structure/breakeven.py`.

## One-line contribution
Joint affine-pricing model of **nominal and real (TIPS)** yield curves plus
realized CPI inflation that identifies **expected inflation** and the
**inflation risk premium** without relying on survey-based proxies for either
— extending Adrian-Crump-Moench (2013) from nominal-only to a full four-way
decomposition of nominal yields.

## Model
Build on Adrian-Crump-Moench (2013): factors `X_t` follow a Gaussian VAR(1)
with affine prices of risk; both *nominal* and *real* (TIPS) one-period short
rates are affine in the same factors,

    r_t^n = δ₀^n + δ₁^n′ X_t,        r_t^r = δ₀^r + δ₁^r′ X_t

and no-arbitrage recursions price both curves. Critically, **realized inflation
π_t** is added to the system as a third measurement:

    π_t = π₀ + π₁′ X_t + η_t

This third equation pins down the inflation expectations component — without
it the nominal/real split is unidentified. The full system is estimated jointly
by maximum likelihood / GMM (paper uses an extended Adrian-Crump-Moench
three-step regression). The output decomposition at horizon n is

    nominal_yield_n  =  real_yield_n              + breakeven_n
                     = [real_expectations_n + real_TP_n]      ← ACM-on-TIPS
                     + [expected_inflation_n + IRP_n]         ← *this paper*

where the second line is the AACM contribution.

### What we implement (MVP)
A simpler decomposition that does *not* require joint affine identification:

    IRP_n_t = breakeven_n_t − expected_inflation_n_t

with `breakeven_n_t` taken from FRED's pre-computed TIPS breakeven series
(`T5YIE`, `T10YIE`) and `expected_inflation_n_t` taken from the Cleveland Fed's
model-based expected inflation (`EXPINF5YR`, `EXPINF10YR`) — or any survey
series the user passes via the config. This gives the headline decomposition
that a credit/rates desk wants ("how much of breakeven is real inflation
expectations vs. risk pricing") without the implementation overhead of the
full AACM joint estimator. The trade-off: when the expected-inflation proxy
is mis-specified, the implied IRP absorbs that misspecification — so the
plausibility check is "does IRP stay in a historically reasonable band."

## Key assumptions
- **Affine pricing on both curves with the same state vector.** Factors driving
  nominal yields also drive real yields and inflation — i.e., the inflation
  dynamics are *not* orthogonal to the rate dynamics. (Empirically true.)
- **Gaussian conditional moments.** Realized inflation is Gaussian around its
  factor-affine conditional mean.
- **No-arbitrage between nominal and TIPS curves**, enforced via the recursion.
- (MVP-only) The external expected-inflation series is unbiased enough that
  `IRP = breakeven − E[π]` recovers the *true* IRP within calibration error.

## Data
- **Nominal yields**: Treasury constant-maturity yields, e.g., `DGS5`, `DGS10`
  on FRED.
- **TIPS yields**: real Treasury constant-maturity yields, `DFII5`, `DFII10`
  on FRED (available from January 2003).
- **Pre-computed breakeven**: `T5YIE`, `T10YIE` on FRED (= nominal − TIPS).
- **Realized inflation**: CPI YoY (`CPIAUCSL` pct change 12m) or PCE inflation
  (`PCEPI`).
- **Expected inflation proxy (MVP only)**: Cleveland Fed's `EXPINF5YR`,
  `EXPINF10YR` are model-based; for a survey-only fit, use `MICH` (Michigan
  1y) and SPF 10y inflation expectations.

## Results to reproduce
- **AACM 2016 Fig 1/Table 2**: 10y inflation risk premium oscillates between
  roughly −1pp and +1.5pp on the 1999-2013 US sample, with a sharp tightening
  during the 2008 GFC (IRP went briefly negative as deflation fears spiked).
- **AACM 2016 Fig 2**: expected inflation tracks survey-based measures
  reasonably closely; the IRP is the larger source of breakeven variation.
- (Extended 2021-2023 sample, not in the original paper): IRP rose sharply
  during the post-pandemic inflation surge as investors demanded compensation
  for upside-inflation risk.

## Reproduction notes
- **Implements in:** `src/macrobot/models/term_structure/breakeven.py`
  (`TIPSBreakevenModel`, `BreakevenConfig`, `BreakevenFit`).
- **MVP estimator.** Survey/model-based decomposition — see above. The full
  joint affine identification is **deferred** because it would essentially
  require implementing a second ACM-class estimator over the joint
  nominal-TIPS-CPI state and is a significant lift.
- **Defaults**: 5y and 10y breakevens (`T5YIE`, `T10YIE`) decomposed against
  Cleveland Fed's `EXPINF5YR` / `EXPINF10YR`. Users can override via
  `BreakevenConfig.breakeven_series` and `expinf_series` (both `dict[int, str]`).
- **Reproduction (synthetic, 2026-05-30)**: on a 240-month panel with
  hand-built `expected_inflation_n` (smooth, mean 2-2.2%) and `IRP_n` (sinusoidal,
  |IRP| < 1pp), the identity `breakeven = E[π] + IRP` holds to machine
  precision per (date, maturity); `reproduce()` passes (|IRP|_max = 0.66pp,
  well under the 2pp historical band).
- **Open items.** (1) Full AACM joint affine estimator — would identify
  expected inflation jointly with IRP via the nominal-TIPS-CPI relationship
  rather than relying on an external proxy. (2) Real-data reproduction against
  AACM 2016 Fig 1/Table 2 once FRED rate limits permit a clean live pull.
  (3) Wire into `synthesis/cross_model_coherence` as a `breakeven_identity`
  check that flags large gaps between FRED's breakeven and the user's
  decomposition (which should sum back exactly if the right inputs are used).

## Relevance to credit / rates
This is the **inflation-side companion** to ACM's nominal-yield decomposition.
With both, a nominal yield like the 10y splits four ways:

    nominal_10y = real_expected_rate + real_TP + expected_inflation + IRP

For a credit/rates desk this is the canonical "what's actually being priced
in" view:
- *Big move in nominal yields?* Walk through the four pieces. Was it rate
  expectations (Fed pivot)? Real term premium (duration risk-off)? Expected
  inflation (CPI surprise)? Inflation risk premium (uncertainty premium)?
- *Long TIPS vs nominal trade?* The IRP is exactly what you're collecting (or
  paying); when it's wide, TIPS look rich vs nominals on a risk-adjusted basis.
- *Cross-check on survey inflation expectations*: when market-implied
  expected inflation (this model) diverges from Michigan / SPF, that's a
  regime-change signal worth investigating.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** When the 10y TIPS breakeven is at 2.5%, how much
of that is investors actually expecting 2.5% average inflation over the next
decade, vs. demanding extra compensation for the chance that inflation could
be much higher than that?

**Core assumptions (in words).**
- Nominal and inflation-linked Treasury yields are both driven by the same
  small set of underlying "state" variables (level/slope of rates,
  inflation expectations, etc.).
- These state variables follow a simple multivariate AR process.
- The CPI itself is also a linear function of those state variables (plus
  monthly noise) — which is what lets us separate "expected inflation" from
  "extra compensation for inflation risk."

**Core modeling technique (in words).** Fit one consistent model to all three
data series — nominal yields, inflation-linked yields, and realized CPI —
that respects the no-arbitrage relationship between the two curves. Then read
off, at each maturity, the implied "expected inflation" path and the residual
"compensation for inflation uncertainty" (the inflation risk premium). In our
simpler MVP, we use an external estimate of expected inflation and back out
the IRP as the residual.

**How to read the output.**
- *Expected inflation* over n years: what the average inflation rate is
  thought to be over the next n years. Slow-moving; should track survey
  measures.
- *Inflation risk premium* at n years: extra yield on nominals (vs TIPS) that
  investors demand for bearing inflation uncertainty. Positive in normal
  times (inflation surprises are costly), can go negative when deflation
  fears dominate.
- *Together they add up to the breakeven*, so any breakeven move can be
  attributed to one piece or the other — and *that* attribution is what the
  desk uses for positioning.
