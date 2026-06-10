# Measuring Monetary Policy at the ZLB (Wu & Xia, 2016)

**Citation:** Wu, J. C. & Xia, F. D. (2016). "Measuring the Macroeconomic Impact
of Monetary Policy at the Zero Lower Bound." *Journal of Money, Credit, and
Banking* 48(2-3): 253–291.
**Link:** https://onlinelibrary.wiley.com/doi/10.1111/jmcb.12300
**Series:** Atlanta Fed monthly Wu-Xia shadow rate (FRED: `WUXIASHADOWRATE`).
**Family:** term_structure (policy-stance signal)
**Status:** reproduced (synthetic) — on a 30-year monthly panel with two
designed ELB episodes (FFR pinned at the floor, shadow rate ramping to ≈ −2.5%),
the wrapper labels the ELB windows as `accommodative_zlb` >50% of months,
reports `track_corr` ≥ 0.85 on the FFR > 0.5% sub-sample (passes the
`reproduce()` check), and surfaces an `implicit_easing` gap of ~ −2pp during
the ELB periods. Implementation: `models/term_structure/shadow_rate.py`.

## One-line contribution
Provides a **single number for the stance of monetary policy** that's
informative even when the federal funds rate is pinned at the ELB —
unifying the conventional rate-setting and unconventional (QE / forward
guidance) channels into a single comparable measure that can be slotted
into any policy-rule or stress-test framework.

## Model
Three-factor **shadow-rate term-structure model** (SRTSM) — a Gaussian
affine model with the constraint that the observable short rate equals
`max(0, s_t)` where `s_t` is a latent *shadow short rate* affine in three
yield-curve factors. Estimation under no-arbitrage with affine prices of
risk; Wu-Xia's contribution is a **closed-form approximation** to the
forward rates that sidesteps the iterative numerical simulation a true
Black (1995) model would need (their equation 9 / Theorem 1). With the
approximation in hand, the model is estimable by extended Kalman filter
in standard time.

The output: a monthly `shadow_rate` time series that
- equals the nominal FFR closely when the FFR is clearly off the floor;
- drops sharply negative during ELB periods (≈ −2 to −3% during the
  2014 peak of the Fed's QE3 + forward-guidance regime);
- lifts back to track the FFR as the Fed normalizes (post-2015 and post-2022).

## Key assumptions
- The 3 latent factors are sufficient to span the curve (standard in the
  ATSM literature; same assumption as ACM).
- The ELB binds via `r_t = max(0, s_t)` exactly. (Approximately true — in
  reality the effective floor was 5-25 bp, not 0.)
- Gaussian Q-measure dynamics and constant prices of risk.
- The closed-form forward-rate approximation is accurate enough for
  estimation. (Wu-Xia show it's within ~5 bp of the true model at typical
  parameter values.)

## Data
- Treasury constant-maturity yields (Wu-Xia use the unsmoothed Fama-Bliss
  panel; FRED's `DGS*` series are the public substitute).
- The Atlanta Fed publishes the **estimated shadow rate** monthly via FRED
  as `WUXIASHADOWRATE` (1990-present), which is what this wrapper consumes.
  Reconstructing the SRTSM ourselves is a future extension — see notes.

## Results to reproduce
- **Shadow rate goes deeply negative during ELB regimes.** Peak ≈ −3% during
  the 2014 episode (when the Fed was simultaneously doing QE3 and explicit
  forward guidance); peak ≈ −1.5 to −2% during the 2020-2021 COVID-response
  episode.
- **Shadow rate tracks the FFR closely off the ELB** — Wu-Xia 2016 Figure 1
  shows essentially identical paths during the pre-2008 and 2015-2019 windows
  (correlation ~0.99+).
- **Shadow-rate-implied policy stance recovers the FOMC's documented intent**
  during the ELB period — implicit easing peaks coincide with QE3 announcement
  and forward-guidance strengthening.

## Reproduction notes
- **Implements in:** `src/macrobot/models/term_structure/shadow_rate.py`
  (`WuXiaShadowRateModel`, `ShadowRateConfig`, `ShadowRateFit`, `STANCE_LABELS`).
- **Consumes published series — does not rebuild the SRTSM.** Building the
  full Wu-Xia closed-form-approximate SRTSM would add several hundred LOC
  for marginal practical value: the Atlanta Fed publishes the estimated
  series monthly, with well-documented methodology and good historical
  coverage. A future extension could fit the SRTSM independently for
  vintage / robustness analysis; not in this MVP.
- **Synthetic reproduction (2026-05-31)**: 30-year panel with two ELB
  episodes (FFR floored at ~10 bp, shadow ramping to ≈ −2.5% in the trough).
  The wrapper correctly labels ELB months as `accommodative_zlb`, reports
  `track_corr ≥ 0.85` on the off-ELB sub-sample (passes `reproduce()`),
  and computes an `implicit_easing` gap of ~ −2pp during ELB windows.
  Live FRED ingest pending a clean rate-limit window.
- **Stance classifier**: 5 buckets keyed off shadow-rate level —
  `accommodative_zlb` (< 0), `accommodative` (< 0.5%), `neutral` (1.5–3%),
  `tight` (> 3%), `very_tight` (> 5%). Thresholds match a rough
  "neutral nominal range = neutral real (0.5%) + neutral inflation (2%)"
  view; users with different neutral-rate assumptions should override.
- **Open items.** (1) Real-data live reproduction on FRED 1990-now (pending
  FRED rate-limit window); (2) wire into `synthesis/regime_view` as an
  additional rate-stance evidence field (`evidence["shadow_rate"]` and
  `evidence["implicit_easing"]`); (3) optional full SRTSM reconstruction
  for vintage / methodology comparison.

## Relevance to credit / rates
- *During ELB regimes:* the nominal FFR is uninformative about policy stance;
  the shadow rate is the right number to read for rate-trade positioning,
  Taylor-rule comparisons, and policy-stress scenarios. The Fed SA-2026 CCAR
  analog scenario takes FFR to 10 bp by Q2; under that path, the implied
  shadow rate via the Wu-Xia mapping would be deeply negative — a meaningful
  "effective monetary stance" signal that the nominal-FFR row in the scenario
  panel can't carry on its own.
- *Off the ELB (current regime, May 2026):* shadow ≈ nominal FFR; the
  decision-relevant Wu-Xia signal is the *gap* — large negative gap = QE/
  forward-guidance still delivering "below-the-line" accommodation; large
  positive gap = QT/hawkish guidance delivering implicit tightening above
  the FFR.

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** When the Fed cuts rates to zero and can't cut
further but keeps easing via bond purchases and forward guidance, how do
you measure "how easy is policy, really?" The nominal Fed funds rate stays
at zero whether the Fed is delivering one QE program or three.

**Core assumptions (in words).**
- The yield curve still contains information about the "true" stance of
  policy even when the short rate is pinned at zero — because the term
  structure incorporates expectations of how long zero will last and what
  comes after.
- A latent "shadow" short rate (what the policy rate would be if there were
  no zero lower bound) can be backed out from the curve under no-arbitrage
  pricing.
- The relationship between shadow and observed short rates is simply
  `observed = max(0, shadow)` — fine for most practical purposes.

**Core modeling technique (in words).** Set up the standard 3-factor
affine yield-curve model (same family as ACM), but add the ELB constraint
that the observed short rate can't go below zero. Wu-Xia's trick is a
closed-form approximation to the resulting yield formulas so the model can
be estimated by Kalman filter at normal speed. The Atlanta Fed publishes
the estimated shadow rate monthly.

**How to read the output.**
- *Shadow rate:* the model's estimate of "what the policy rate would be
  if it could go negative." Equals the nominal FFR when both are positive;
  goes negative when the Fed is at the ELB but still easing via UMP tools.
- *Shadow-vs-FFR gap:* magnitude of "implicit easing" the unconventional
  toolkit is delivering. Big negative gap during 2014 (QE3 + guidance);
  big negative gap during 2020-2021 (COVID response).
- *Stance label:* current bucket — useful as a "where do we stand vs
  history" reference.
