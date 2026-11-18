# STATUS — project state & handoff

> Living handoff doc. Read this **second** (after `CLAUDE.md`) at the start of a session.
> It records what is built, what is verified, how to run it, and what to do next.
> Update it as work progresses.

_Last updated: 2026-11-18 (iteration 62). **Metros, consumer early warning, SCE source** — (1) `ConsumerMetroModel` (`consumer_metros`, prefix `metro_`): mortgage and auto delinquency betas to national unemployment (+ national home prices for mortgages) for 386 metro areas from the Consumer Credit Explorer (`phil_cce` now maps `M<cbsa>` geographies; one listed metro file 404s and is skipped; cache is ~160MB). Kit: `kit["consumer"]["metros"]` compact rows, `stress_response(...)["metros"]`. (2) New source `data/nyfed_sce.py` (NY Fed Survey of Consumer Expectations chart workbook: delinquency, job-loss, unemployment, income expectations overall and by age / income / education / region; credit-access and financial-situation net balances). (3) `models/credit/consumer_early_warning.py`: marginal-predictive-content screen of 5 SCE and 6 large-bank card indicators (FR Y-14M via FRED) against the card charge-off rate at leads 0-8q (best leads come out at 4-5q, not at the cap); 7 of 11 lead (card 30+ dpd, minimum-payment share, 90th-pct utilization, 10th-pct score, SCE unemployment / credit-access / financial-situation expectations); SCE delinquency expectations are coincident, not leading. Bundle block `consumer_watch`; TCRED Forecasts → Consumer Watch. Caveat: ~40 quarters, one loss upswing. The large-bank data has no delinquency by score band (only score percentiles and <660 origination share), so "cards by score" is not available publicly. 357 tests.

_Previous: 2026-11-18 (iteration 61). **Consumer segments: credit score, neighbourhood income and all 51 states** — new source `data/phil_cce.py` (`PhilFedCCESource`: Philadelphia Fed Consumer Credit Explorer per-geography JSON, discovered from the tool page, cached 7 days under `data/cache/phil_cce/`; ids `CCE_<GEO>_<SEGMENT>_<MEASURE>`). `consumer_segments` now fits 256 equations: state unemployment / home-price betas for 50 states + DC, state mortgage and auto delinquency (stock share of borrowers), the NY Fed all-debt flow for 11 states, age × product, prime / nonprime × product, low-mod / mid-upper income × product, and the subprime share of consumers. Wrong-signed unemployment terms are now dropped too (`nonnegative_prefixes`). Findings: prime-band delinquency has no macro link (score absorbs it); the Philadelphia Fed card stock measure barely moves with the cycle, so cards are not modelled by state; income cut starts 2014 (no recession in sample). Kit `consumer` block now carries `grids`, `mix`, `state_measures`. 351 tests. Auto loan tapes are out of scope here (user has them in another process). Next options: metro files from the same source; large-bank card data by score; SCE expectations as a leading indicator.

_Previous: 2026-11-18 (iteration 60). **Consumer segments: delinquency by age band and state** — `models/credit/consumer_segments.py` (`ConsumerSegmentModel`, subclass of `ABFCollateralModel`, stored prefix `seg_`) fits 57 satellites on the NY Fed report's age and state tables (`nyfed_hhdc.parse_segments`): 24 age × product equations (all debt, cards, auto, mortgage; 2000+) and, per state (11), state unemployment on national, state home prices on national, and delinquency on the two state drivers. Price terms that come out positive are dropped and refit (`nonpositive_prefixes`) — home prices survive only in CA, NJ, NV. Unusable (R² < 0.05): cards 18-29, auto 60-69. Kit: `kit["consumer"]`, `stress_response(..., regional={"TX": {...}})` for a local shock; `_run_classes` now shared by ABF and consumer. TCRED Stress Lab → Consumer segments view. Candidate sources for score / income / all-state cuts are listed in `docs/DATA_SOURCES.md`. 347 tests. Next: credit-score and income cuts (Philadelphia Fed Consumer Credit Explorer + large-bank card data), then SEC auto loan tapes.

_Previous: 2026-11-18 (iteration 59). **ABF step 3 of 3: regime playbook** — `synthesis/abf_playbook.py` joins the desk spread file `data/desk/abf_spreads.csv` (seeded with placeholder levels tagged `source=generic`; the desk overwrites them) with the tranche headroom each scenario-library regime uses, and ranks the generic structures by spread per point of headroom used (floor 5 points; at-risk/loss tranches never picked; classes with no usable loss equation listed unranked). Fixed/floating rate flag and an extension-risk label per structure. Shipped as `abf_playbook` in the TCRED bundle; TCRED Forecasts → ABF Playbook tab. Spreads do not move with the regime (no public tranche-spread history), so it ranks carry vs cushion, not mark-to-market. 341 tests. Next: segmented consumer models (age / state / credit score) from the NY Fed HHDC workbook already cached.

_Previous: 2026-11-17 (iteration 58). **ABF step 2 of 3: generic deal
structures — collateral stress → tranche headroom.**

- `synthesis/abf_structures.py`: `GENERIC_STRUCTURES` (11 illustrative deals:
  card trust, unsecured consumer, prime / subprime auto, private student,
  non-QM, CRE CLO, BSL CLO, MM CLO, equipment, oil & gas PDP) as
  `StructureSpec` / `TrancheSpec` config. **All base losses and tranche loss
  multiples are assumptions, not estimates** — the user chose generic over
  their own deals for now; own deals should override later.
- loss_multiple: annual stress m = 1 + β·Δloss / max(level, sample mean)
  (`abf_<key>_mean` added to `abf_collateral`); lifetime M = 1 + (m−1)·
  min(stress_years=2, WAL)/WAL (revolving: M = m); headroom used =
  (M−1)/(multiple−1); status intact / eroding ≥25% / at risk ≥50% / loss ≥100%.
  dscr (PDP): Δcash flow = (1−hedge)·price / (1−opex share); cash trap 1.25×.
- An "equivalent rating" readout was tried and dropped: any ×1.02 stress
  demoted every tranche a notch, which read as a rating call.
- Kit `abf.structures`, `stress_response(...)["abf_structures"]`, checks carry
  `expected_structures`. TCRED Stress Lab third toggle "ABF structures"
  (`&panel=structures`). Live recession preset: card BBB 58% used, BSL CLO BB
  69%, MM CLO BB 76%, equipment BB 154% (loss); all AAA ≤ 19%.
- Next: step 3 — regime playbook (spread per unit of stressed loss by asset
  class, from TCRED's new-issue ABS spread tracker). **335 pass**.

Iteration 57 (2026-11-17). **ABF step 1 of 3: loss and
collateral-value responses by asset class in the Stress Lab.**

- User runs a full ABF shop (personal, student, cards, aircraft leases, CLOs,
  single-name corporates, data centers, royalties, PDPs/oil). Plan agreed:
  (1) loss paths by asset class ✅ this iteration, (2) collateral loss → tranche
  cushion (needs structures), (3) regime playbook ranking asset classes by
  spread per unit of stressed loss (use TCRED's new-issue ABS spread tracker).
- `data/nyfed_hhdc.py` `NYFedHouseholdDebtSource`: NY Fed Household Debt and
  Credit workbook (newest quarter, cached) → `HHDC_NEW90_<TYPE>` (flow into
  90+ dq) and `HHDC_DQ90_<TYPE>`; the public source for auto and student.
  `openpyxl` + `xlrd` now declared in pyproject.
- `models/credit/abf_collateral.py` `ABFCollateralModel` (`abf_collateral`,
  CLASS-style, ex-pandemic): 8 loss equations + 6 collateral-value / cash-flow
  drivers. Live Δu elasticities (pp per pp): cards 0.63, personal 0.51, CRE
  0.33, resi 0.22 (+ home prices −0.008/%), C&I 0.18, leases 0.11, auto 0.06
  (+ used-car prices −0.025/%, t −4.0). Drivers per pp u: home prices −3.3%,
  used cars −2.1%, CRE prices −7.1%, WTI −7.5% (R² 0.10), gas −14.8%, air
  traffic −4.8%. **Student loans: R² 0.00 → flagged not usable, held at
  baseline** (sample also drops 2020Q2-2025Q4 reporting gap).
- Lags of 2 and 4 quarters were tried for resi / CRE / auto / student and fit
  worse than contemporaneous 4q changes; CRE price was dropped from the CRE
  loss equation (wrong sign next to unemployment).
- Kit: `abf` block + inputs `hpi_pct`, `car_pct`, `oil_pct` (extra on top of
  the unemployment-implied move); `stress_response(...)["abf"]`; checks carry
  `expected_abf` so the TS mirror is verified. TCRED Stress Lab has a
  "Markets & corporate | ABF collateral" toggle (`&panel=abf`).
- Not modelled, named in the UI: aircraft values/lease rates, data centers,
  royalties, CLO tranches. Bank/bureau aggregates ≠ securitized pools.
  **331 pass**.

Iteration 56 (2026-11-17). **Stress Lab: no dead sliders —
rates vol, funding and bank tightening now reach spreads/losses; satellites
refit without the pandemic quarters.**

- User report: "volatility doesn't do much; a few factors do not change the
  paths at all." True — the rates-vol and funding overlays only flipped stance
  votes, bank tightening moved card losses only, and unemployment barely moved
  anything (+2pp → HY +23bp, card charge-offs +0.15pp).
- **Root cause of the weak unemployment response: 2020Q2-2021Q4.** Unemployment
  +10pp while transfers/forbearance pushed charge-offs down. `StressSatelliteConfig
  .exclude_start/_end` now drops those quarters from every equation (set both
  None for full sample). Δu elasticities with → without: card 0.07 → 0.63
  (t 5.4), C&I 0.12 → 0.19, Baa spread 0.03 → 0.19 (t 2.7).
- Spread equation gains Δln rates vol (+0.28, t 1.7) and Δfunding z (+0.08,
  t 1.4) — 1997+, R² 0.66; loose, right-signed. C&I loss equation gains SLOOS
  C&I (`DRTSCILM`, +0.008/pt, t 4.6, R² 0.51) — with it the ΔBaa term falls to
  0.02 (collinear), so VIX alone barely moves C&I losses. Slope coefficient is
  now −0.10 (t −1.2; was +0.07, insignificant either way). Optional regressors
  (`OPTIONAL_REGRESSORS`) are used when the panel has them.
- `transmit(..., vol_mult=, funding_z=)`: overlay × VIX-implied totals feed the
  spread equation; `scenario_impact` passes them (overlay-only scenarios too).
- Fair-value shift now includes unemployment-driven widening
  (`hy_per_baa·b_u·Δu`): spread paying for higher expected losses is not
  "cheap" — otherwise a +2pp unemployment shock read RISK-ON.
- Kit v2: scenario spread fans keep proportional width around the shifted
  median; 10y gets a ±1σ rates-vol cone scaled by the vol multiple
  (`paths.ust10_band`). `test_every_input_moves_a_path` guards against dead
  inputs. TCRED Stress Lab draws scenario bands and a "moves …" caption under
  each slider. Live: unemployment +2pp → HY +153bp, card +1.26pp; rates vol ×2
  → HY +77bp; funding +2σ → HY +65bp; recession preset HY −17.1% (was −10.5%).
- EBITDA now responds to unemployment: `ebitda` satellite equation, 4q % change
  in nonfinancial corporate EBITDA (NIPA net operating surplus + depreciation,
  `W326RC1Q027SBEA` + `B456RC1Q027SBEA`) on Δu: −2.45% per pp (t −6.7, R² 0.25,
  ex-pandemic). `Transmission.d_ebitda_pct`; the kit's EBITDA slider is now an
  *extra* overlay (presets cut to −10 / −4 so totals stay ≈ −15 / −5).
  Aggregate corporates understate levered mid-market cyclicality. **325 pass**.
- Next (user ask): make this usable for ABF — regime → asset-class targeting.

Iteration 55 (2026-11-17). **Interactive Stress Lab (user-set
macro shocks → credit paths) + Forecasts tab split into sub-tabs.**

- `synthesis/stress_kit.py`: `build_stress_kit` packs baselines (policy, 10y,
  HY/IG fans, corporate + card loss paths, SOFR), transmission assumptions,
  satellite elasticities, fair-value sensitivities, total-return pieces,
  stance thresholds (`views.STANCE_THRESHOLDS`) and floating-rate loan
  assumptions into the bundle's `stress_kit`. `stress_response(kit, inputs)` is
  the reference what-if on the kit alone; TCRED's `lib/stressEngine.ts` mirrors
  it line for line. The kit ships `checks` (library scenarios evaluated by the
  authoritative `scenario_impact`); `tests/test_stress_kit.py` and the browser
  (`verifyKit`) both assert equality — a drift shows as a red chip in the UI.
- Inputs: core PCE, unemployment, VIX, bank tightening, term premium, policy
  move; extra rates-vol / funding overlays; borrower EBITDA (coverage only);
  repricing speed (immediate / 6m / 12m). Losses move linearly to their 12m
  change.
- **Stance fix found while testing:** a custom recession-type shock read
  RISK-ON because rates vol and funding sat at baseline. `stress_satellites`
  gained two equations (1990+ / 1997+, 4q changes on ΔVIX): Δln rates vol
  +0.020 per VIX pt (R² 0.22), Δfunding z +0.050 per pt (R² 0.18). They feed
  `Transmission.vol_mult` / `d_funding_z`, `scenario_impact` and the kit; the
  preset library's hand-set vol/funding numbers were removed where VIX now
  drives them. `MacroScenario.ebitda_pct` added (recession −15, risk-off −5;
  an assumption) so presets don't show coverage improving on rate cuts alone.
- `floating_rate_credit` emits its loan/borrower assumptions as `cfg_*` rows.
- TCRED Forecasts tab is now five sub-tabs (`?view=`): Overview (regime,
  stance, tiles, total return, skill — one screen), Credit, Rates & Macro,
  Stress Lab (`&preset=<name>` deep link; preset table below), History.
  **319 pass**.

Iteration 54 (2026-11-17). **Pensford curve now read from the
ccflows-ui crawler's saved file (freshness-gated).**

- `ccflows` `pensford_rates()` can no longer fetch: the public XML it reads
  (`FWDCurveTable.xml`) was retired (404). ccflows-ui's `pensford_crawler`
  replaced it and saves the curve to
  `~/ccflows-ui/workspace/pensford-sofr.rates.json` while ccflows-ui runs.
- `PensfordSource.forward_curve` now picks the newest of that file
  (`ccflows_curve`, stamped `fetched_at`; override `CCFLOWS_RATES_FILE`) and a
  manual export in `data/pensford/`, and returns None past `max_age_days`.
  `floating_rate_credit` uses a Pensford curve only if ≤7 days old
  (`pensford_max_age_days`), else the bias-corrected Treasury path; emits
  `pensford_curve_age_days`. Live: the saved curve is from 2026-10-07 (41 days)
  → not used. TCRED Private Credit panel states the age and how to refresh.
- macrobot does not call Pensford's projection API itself. **313 pass**.

Iteration 53 (2026-11-17). **Treasury zero-coupon source built;
term premium now reproduces the NY Fed series to 11bp (was 86-93bp).**

- `data/treasury.py` `TreasurySource` (was a stub): the Fed's Gürkaynak-Sack-
  Wright daily curve (`feds200628.csv`, 1961+), cached with a 12h TTL.
  `svensson_zero_yields` computes zero yields at any monthly maturity from the
  published parameters (matches the published SVENY columns to 4 decimals);
  `zero_curve_grid` returns the month-end 1..N-month grid ACM needs.
- **Correction:** the ACM term-premium bias vs the NY Fed was *not* the curve.
  Same model, 1990-2026 comparison: CMT curve fit from 1990 → RMSE 86bp, bias
  +66; GSW fit from 1990 → RMSE 89, bias +70 (only correlation of changes
  improved, 0.89 → 0.95); **GSW fit from 1971-09 → corr 0.999, RMSE 12bp, bias
  +10**; from 1961-06 → RMSE 19, bias −18. The estimation sample sets the
  level: a low-rate sample has a lower long-run short rate, so more of the
  yield is labelled premium.
- `ACMModel.from_treasury`; new `ACMZeroCurveModel` (`acm_gsw`: GSW zeros,
  1971-09+, OLS VAR as the NY Fed uses), registered. `tp_10y` / `erate_10y`
  ensemble concepts now use it instead of the CMT-based ACM (which stays for
  yield forecasts and the scenario engine). `validate_acm_termpremium.py`
  gained `--curve gsw|cmt` (default gsw, 1971-09): full-sample corr 0.999,
  RMSE 11bp, bias +7bp over 662 months. Needs `xlrd` (installed in .venv; not
  in pyproject).
- Live: 10y term premium **0.72%** (the short-sample CMT fit said 0.96%; a
  1990-sample fit says 1.56%; NY Fed's latest 0.68%). Expected short rate over
  10y 4.15%. Ang-Piazzesi still says 1.00% — it has the same short-sample issue.
- Still a stub: FRED-MD / BLS / BEA sources. **311 pass**.

Iteration 52 (2026-11-17). **Spread outlook by rating bucket
(BBB / BB / B / CCC).**

- `credit_spread` proxy mode now also forecasts ICE OAS by rating
  (`rating_series`: BAMLC0A4CBBB, BAMLH0A1HYBB, BAMLH0A2HYB, BAMLH0A3HYC): same
  Baa-history dynamics, each bucket scaled by its own log-change vol ratio
  (live BBB 1.16, BB 1.74, B 1.51, CCC 1.22), with per-bucket move odds.
  Level conditioning uses the market-wide Baa level, not the bucket's own.
- Live 12m: BBB 112bp → median 117 (90% 76-201); BB 196 → 208 (110-470); B 357
  → 376 (217-762); CCC 1310 → 1366 (875-2417). CCC is near its 3y wide while
  BB/B are mid-range — dispersion the single HY index hides.
- TCRED Forecasts → Spread Outlook: four rating fans under HY / IG.
  **307 pass**.
- Remaining follow-ups: Treasury / FRED-MD data sources.

Iteration 51 (2026-11-17). **Front-end policy-path model —
bias-corrected market path beats no-change; Taylor rule kept as a gauge.**

- `models/term_structure/policy_path.py` `PolicyPathModel` (`policy_path`, refs
  Gürkaynak-Sack-Swanson 2007; Taylor 1993): fed funds path = 3m Treasury
  forwards anchored to current funds (DFF) + **median historical forward error
  per horizon** (forwards over-predict: −0.17 / −0.18 / −0.46pp at 1/2/4q);
  band = 16/84% of those errors; raw path kept (`market_raw_h*`). Inertial
  Taylor rule (core PCE y/y, CBO unemployment gap; ρ 0.92, LR inflation 1.71)
  → `rule_prescription`, `rule_gap`, rule path.
- **`backtest_policy_path`** (quarterly origins 2000-25, bias from errors
  realized by each origin; RMSE 3/6/12m): policy_path 0.40 / 0.72 / 1.36 vs
  no-change 0.46 / 0.84 / 1.52, raw forwards 0.47 / 0.77 / 1.43, rule 0.49 /
  0.89 / 1.55. By MAE the path only ties no-change at 6-12m (1.05 vs 1.01) —
  the gain is in large moves. Nominal-90% error band covered 79-84%.
- Live: funds 3.88% → 4.03% in 12m (68% 2.34-4.96; raw forwards 4.50%). Rule
  prescription 5.33% → policy 145bp easy vs the rule.
- `floating_rate_credit` fallback path is now de-biased the same way
  (`PolicyPathModel.bias`): coupon 9.25% → 9.41% at 12m (was 9.68%).
- Ensemble `policy_rate` gains the member; scorecard concept
  `policy_rate_12m` = BEATS. TCRED Forecasts: **Policy Path** panel (5 tiles +
  path / band / raw forwards / rule). **306 pass**.
- Remaining follow-ups: Treasury / FRED-MD data sources, rating buckets.

Iteration 50 (2026-11-17). **Stale-cache bug fixed (dashboard was
on June data); spread forecast rebuilt as a calibrated distribution; scenario
stance nets out fair value.**

- **FRED cache never expired** — open-ended pulls first cached in June were
  served for 5 months (HY OAS showed 2.74% vs 3.34% actual; 10y ~4.45% vs
  5.15%). `FredSource` now refreshes open-ended, non-vintage pulls after
  `cache_ttl_hours` (12h), serves the stale copy only if the refetch fails;
  closed windows / vintages stay cached. All models re-run on fresh data.
  **Live numbers in iterations 43-49 above predate this fix.**
- **`credit_spread` redesign** (proxy mode, default via `from_fred`): the ICE
  history here is ~3y, so the old gap AR(1) jumped to a short-sample fair value.
  Now: dynamics from 40y of month-end Baa−10y. Point = median of h-month
  proportional changes; fan = weighted quantiles with level conditioning
  (`change_sample`: nearest 33% of starting levels carry half the weight);
  HY/IG scaled by log-change vol ratio (live 1.38 / 1.16); p05/p95 rows;
  12m move probabilities; fair value = Baa log gap to a 1990+ regression on
  log VIX / slope / 10y (R² 0.67), a signal not a path driver.
  **`backtest_spread_density`** (310 origins 2000-25, 3/6/12m): median RMSE
  0.434/0.631/0.836 ties no-change 0.434/0.625/0.840, beats mean reversion
  0.441/0.648/0.876; pinball 0.081/0.122/0.168 vs level benchmark
  0.085/0.129/0.185; 5-95% coverage 91/89/87%. Script
  `scripts/validate_spread_distribution.py`. Caveat: the 5% HY tail (≈2.1%) is
  below HY's all-time tight.
- Live: HY 3.34% → 12m median 3.50% (68% 2.68-4.74, 90% 2.11-6.70), P(≥100bp
  wider) 25%, P(≥50bp tighter) 24%, 132bp rich to fair value (z −2.1). IG 0.90
  → 0.94. Total return HY +6.0% / IG +5.5%.
- **Scenario stance**: valuation under a shock = spread move − fair-value move
  (`_hy_fair_value_shift_pp`); term-premium shock now NEUTRAL (was RISK-ON).
- TCRED Forecasts: **Spread Outlook** panel (median, 68/90% bands, fair-value
  line, move odds) replaces the two OAS path charts. **300 pass**.
- Remaining follow-ups: front-end policy-path model, Treasury / FRED-MD data
  sources, rating buckets.

Iteration 49 (2026-11-17). **SEC filings soft data validated —
going-concern language leads defaults; third default variant
`default_cycle_filings`.**

- EDGAR history complete (3,202 cached queries, 2001Q1-2026Q3). 6 peak
  10-K/Q deadline weeks hit the 10k cap → `_uncapped_count` now bisects capped
  windows (rebuilt; test added).
- **Validation** (quarterly 2001-26): going-concern Δ4q corr +0.50 with next-4q
  Δ C&I charge-offs (strongest soft signal found); forbearance recession AUC
  0.74; RSA / Chapter-11 shares and the composite: **no signal** (composite AUC
  0.53; "voluntary petition" mostly boilerplate). Shares are seasonal → use Δ4q.
- `DefaultCycleFilingsModel` (`default_cycle_filings`) = soft + going-concern
  Δ4q (driver chosen post-validation; disclosed). 4q backtest, 24 origins:
  **all 0.234** (hard 0.250, soft 0.488, persistence 0.184) — tames the 2020
  Beige Book false alarm — but ex-COVID 0.176 vs soft 0.136, last-12 0.141 vs
  0.087. All three default variants are ensemble members; inverse-MSE weights
  arbitrate. Still no default model beats persistence on the full sample.
- TCRED Forecasts → Soft Data: filings section now leads with the validated
  going-concern Δ4q tile + forbearance, with a note that RSA/Ch.11/composite
  are context only. **293 pass**.

Iteration 48 (2026-11-17). **Scenarios now propagate through the
models — macro shock → policy & curve → spreads & losses → stance + total
return (gap #1 complete).**

- `models/credit/stress_satellites.py` `StressSatelliteModel` (ref Hirtle et al.
  2016 CLASS): 4q-change OLS, quarterly 1990+ — ΔBaa−10y on ΔVIX/Δu/Δslope
  (R² 0.59; VIX +0.067pp/pt), ΔC&I charge-off on Δu/ΔBaa (u +0.12, Baa +0.15),
  Δcard charge-off on Δu + SLOOS card (u +0.074, SLOOS +0.042). HY/IG OAS =
  4.0× / 1.0× ΔBaa (peak-ratio assumption; ICE history too short here).
- `synthesis/transmission.py`: `MacroShock` (core PCE, unemployment, VIX, SLOOS,
  term premium, policy) → `TransmissionConfig` policy reaction (1.5× core,
  2y 0.8 / 10y 0.4 pass-through, +0.3pp u per +100bp) → satellites →
  `Transmission` chain. **Why satellites, not the forecasting models' own
  coefficients:** tried first — they gave wrong-signed shock responses (+150bp
  10y *tightened* HY 105bp via a 3y-sample slope loading; recession *lowered*
  corporate losses via ρ≈0.98 hazard with negative u loading).
- `SCENARIO_LIBRARY` redefined as macro shocks (term-premium, inflation +2pp,
  recession, risk-off, soft landing); desk-unit fields kept as overlays.
  `credit_total_return` takes a model-derived IG move. Live: recession HY
  −12.1% / IG +0.2% (ΔHY +440bp, card losses +1.8pp); risk-off HY −18.0% /
  IG −5.7%; inflation spike HY −5.3% / IG −6.6%; soft landing +8.6 / +7.1.
- Known quirk: the stance reads spread widening as *cheapness* (term-premium
  shock → RISK-ON) — the pre-existing valuation vote; revisit.
- TCRED Forecasts: Scenario Analysis table shows each link (Δ10y, Δunemp,
  ΔHY/ΔIG OAS, Δcorp/Δcard loss) before stance + TR. **291 pass**.

Iteration 47 (2026-11-17). **Component core-PCE inflation model —
beats Atkeson-Ohanian.**

- `models/macro/component_inflation.py` `ComponentInflationModel`
  (`component_inflation`): quarterly ARX per component — shelter (CPI
  `CUSR0000SAH1`, driver Case-Shiller y/y lag 6q), core goods (CPI
  `CUSR0000SACL1E`, nonfuel import prices `IREXFUELS` lag 1q, 2002+), services
  ex energy & housing (PCE supercore `IA001260M`, avg hourly earnings `AHETPI`
  lag 1q) — aggregated to core PCE (`PCEPILFE`) with least-squares weights
  **constrained to Σw=1** (unconstrained summed ≈0.8 → downward-biased
  forecast). Estimated weights 0.20 / 0.26 / 0.55 ≈ actual PCE shares
  (~0.17 / 0.25 / 0.58). Paths per component + `core_pce_4q_avg`.
- **Backtest** (next-4q avg core PCE, 24 origins 2019Q4-2025Q3, pseudo
  real-time): **1.253 vs Atkeson-Ohanian 1.545 (BEATS); last 12: 0.41 vs
  0.99** — called the 2022-23 disinflation early. `backtest_core_pce` in
  scripts/backtest.py; `atkeson_ohanian` registered as a benchmark id.
- Live: core PCE 2.47% (latest q, ann.) → **2.62% avg next 4q**, ~2.65% by 12m.
- New ensemble concept `core_pce`; regime evidence `core_pce_now_pct`,
  `core_pce_4q_avg_pct`. TCRED Forecasts: **Core PCE Inflation (components)**
  fan chart. 4 tests; **286 pass**.
- Still running: EDGAR filings-distress history download (SEC throttling).

Iteration 46 (2026-11-17). **Consumer credit-loss model (beats
persistence) on TCRED ABS → Trusts; EDGAR filings-distress soft data (code in,
history downloading).**

- `models/credit/consumer_credit.py` `ConsumerCreditModel`
  (`consumer_credit_cycle`, ref Gross-Souleles 2002): the default_cycle logit
  hazard on **credit-card charge-offs** (`CORCCACBS`; swap to `CORCACBS`),
  drivers SLOOS card tightening `DRTSCLCC`, T10Y2Y, UNRATE, saving rate
  `PSAVERT`, lag 2q. Fit 1996+: ρ 0.82, tightening +, saving −; unemployment ≈0
  (COVID broke the link). **Backtest 4q, 24 origins: 0.950 vs persistence 1.033
  (BEATS); ex-COVID 0.62 vs 0.98; last 12 0.44 vs 0.99.** Live: 3.82% → 4.04%.
  New ensemble concept `consumer_loss_rate`, regime evidence, scorecard label,
  `backtest_consumer_credit` in scripts/backtest.py.
- `data/edgar_fts.py` `EdgarFullTextSource` (SEC full-text search phrase counts,
  weekly-summed denominators under the 10k cap, cached, retry/backoff; needs
  `EDGAR_USER_AGENT` — add to `.env`) + `models/credit/filings_distress.py`
  `FilingsDistressModel` (**experimental**; going-concern share of 10-K/Qs,
  forbearance / RSA / Ch.11-petition shares of 8-Ks → log-z composite).
  `update_forecasts` gained an optional `artifacts()` hook (index history CSV
  for reporting). Validation script `scripts/validate_filings_distress.py` —
  **pending the 2001+ history download**.
- TCRED: **Consumer Credit Loss Forecast** panel on ABS → Trusts (tiles incl.
  backtest verdict + fan chart; `CreditPathChart` now exported); Forecasts Soft
  Data panel gained an SEC-filings section (renders once history exists).
- **282 pass**.

Iteration 45 (2026-11-17). **Soft data for defaults — Beige Book
credit-stress index + `default_cycle_soft` (SLOOS + Beige Book drivers).**

- `data/beigebook.py` `BeigeBookSource`: full-report text for every Beige Book
  2001→now (206 releases) across the Fed's four URL/format eras (2001-10
  FullReport.htm, 2011-16 single page incl. full-date variant, 2017+ PDF via
  pypdf layout mode, current year via the landing page). Cached per release in
  `data/cache/beigebook/`; 1 missing 2003 release.
- `models/credit/beige_book.py` `BeigeBookCreditModel` (refs Balke-Petersen
  2002, Loughran-McDonald 2011): credit-stress lexicon − easing lexicon per 10k
  words → z; tone (pos−neg)/(pos+neg) → z; `stress_sentences` pulls verbatim
  quotes. **Validation** (`scripts/validate_beige_book.py`, quarterly 2001-26):
  stress level is *coincident* (NBER AUC 0.90; corr 0.79 with SLOOS), tone
  tracks GDP (+0.39); the **4q change** of stress leads the next-4q Δ C&I
  charge-offs (+0.355) vs level −0.01 (SLOOS level +0.30).
- `default_cycle` generalized: `extra_drivers` + `extra_driver_clip_sd`.
  `DefaultCycleSoftModel` (`default_cycle_soft`) adds SLOOS `DRTSCILM` + Δ4q BB
  stress (±2sd winsorized — chosen after the first backtest, disclosed). In the
  default_rate ensemble + regime evidence.
- **Backtest** (4q-ahead, 24 origins 2019Q2-2025Q1): all — persistence 0.184 <
  hard 0.250 < soft 0.488 (COVID: BB stress spiked, fiscal support kept losses
  low → soft forecast 1.3-1.6% vs ~0.15% realized). **Ex-COVID: soft 0.136 <
  persistence 0.149 < hard 0.212; last 12 origins soft 0.087 vs 0.139 / 0.188**
  — the first default model to beat persistence outside the pandemic.
  `backtest_metrics.csv` refreshed (default_rate rows), so ensemble weights
  reflect the full record incl. COVID.
- TCRED Forecasts tab: **Soft Data — Beige Book Credit Stress** panel under the
  default-cycle chart (stress/tone tiles, hard vs soft 4q loss, index history,
  latest top stress terms, 3 verbatim quotes). Bundle `soft_data` block +
  methodology entry.
- 9 tests; **275 pass**.
- Next: earnings-call/filing soft data (SEC EDGAR full-text search counts of
  "going concern", "covenant waiver/amendment", "liquidity" language), then
  consumer credit-loss model.

Iteration 44 (2026-11-17). **Floating-rate coverage view
(Pensford SOFR → direct-lending coupon → borrower ICR) on TCRED Private Credit.**

- `data/pensford.py` `PensfordSource`: live fixings (1M/3M Term SOFR, SOFR,
  30D avg, Prime) from Pensford's public `live-rates` endpoint (cached; offline
  → cache). The **forward curve API is access-controlled** (403), so the
  projected curve is read from a Pensford Excel/CSV export dropped in
  `data/pensford/` (gitignored; `PENSFORD_DIR` overrides) — layout-tolerant
  parser (title rows, decimals→%).
- `models/credit/floating_rate.py` `FloatingRateCreditModel` (**experimental**,
  ref IMF GFSR Apr-2024 Ch.2): coupon = max(SOFR, floor)+spread; lognormal
  leverage cross-section → share of borrowers with ICR<1x / <1.5x per month to
  36m, baseline and stress (SOFR +200bp, EBITDA −15%). Without a Pensford file
  it uses Treasury 3m forwards shifted to the live Pensford 1M Term SOFR.
  Registered; bundle `floating_rate` block + `MACRO_FLOAT_*` history metrics.
- Live (Treasury fallback): Term SOFR 4.00% → coupon 9.25%, median ICR 1.97x,
  **6.7% of borrowers ICR<1x (stress 24.6% at 12m)**, 27% <1.5x. Leverage
  log-sd 0.45 and the loan terms are assumptions — swap for the book's.
- TCRED: new **Floating-Rate Coverage** panel atop the Private Credit tab (5
  tiles + SOFR/coupon path + distress-share baseline-vs-stress charts).
- 8 tests; **266 pass**.
- Next: drop a Pensford export to switch the curve source; then step 3 —
  default model + soft data (Beige Book, earnings calls).

Iteration 43 (2026-11-17). **Gap-fix loop begins — scenario /
total-return corrections (IG vs HY now realistic).**

- New /loop (2026-11-17) works the gap audit in order: (1) scenario/TR fixes,
  (2) floating-rate SOFR-path view (Pensford forward curve) + borrower interest
  coverage, (3) default-model upgrade incl. SOFT DATA (Beige Book, earnings-call
  text → stress indices), (4) consumer credit-loss model, (5) core-PCE component
  inflation model. Each step also updates the matching TCRED tab.
- `credit_total_return` fixes: (a) scenario spread shocks are HY bp, IG moves
  `ig_spread_beta`=0.4× (was the same bp → IG lost MORE than HY); (b) expected
  loss is per index — charge-off proxy × 3 (HY: ~4% default × 60% LGD) / × 0.1
  (IG); was one shared loss; (c) carry uses the maturity-matched Treasury
  (`ust_5y` for HY, `ust_10y` for IG; falls back to 10y) and emits `base_rate`.
  Scenario labels restated in HY bp; loss_spike now +1pp charge-offs (≈+3pp HY).
- Live: baseline HY +4.3% / IG +3.7%; **risk_off HY −9.2% / IG −4.7%** (was
  −7.0 / −18.3); loss_spike HY −4.7 / IG −0.6. TCRED Forecasts tab shows base
  rate + the beta/loss convention. 3 new tests; **258 pass**.
- Remaining from step 1: model-propagated scenarios (BVAR/SW conditional paths
  → default + spread models) instead of desk-unit shocks.

Iteration 42 (2026-06-15). **Forecast-skill scorecard — which
forecasts to trust, surfaced on the dashboard.**

- `synthesis.forecast_skill(metrics)` → per-concept best model vs its naive
  benchmark with a beats/ties/loses verdict; in the TCRED `forecast_skill` bundle
  block (built from the metrics frame `run_synthesis` already passes) + a
  **Forecast Skill panel** under the dashboard regime tiles. Honest live read:
  **BEATS** — unemployment (Sahm), inflation & GDP (MF-DFM), rates vol (GARCH);
  **NAIVE/LOSES** — 10y (RW-hard), default (≈persistence), funding (RW).
- Refreshed `backtest_metrics.csv` with the credit/rates-vol/forward runs
  (gitignored; regenerate via the backtests). 4 tests; **255 pass**. Both repos
  build + pushed. Commits 57d95a6 (macro) / e58b062 (tcred).

Iteration 41. **Forward-curve accuracy: priced
forward over-predicts; shrinking it toward no-change corrects the bias (but RW
still wins at 12m).**

- `backtest_y10` gains `forward_rw_blend` (½·market forward + ½·no-change). Over
  24 monthly origins (12m-ahead 10y, full Treasury history → powered): **RW 0.34
  < blend 0.36 ≈ DNS 0.37 < raw forwards 0.39 < AP 0.64 < ACM 0.72** (RMSE %).
  Shrinking the priced forward halfway to no-change cuts its error ~8% —
  confirming the term-premium over-prediction bias — but the **random walk is
  unbeaten at 12m**. Actionable read for the desk: fade the priced forward; the
  market-vs-model wedge in the forward-curve view is a real bias, not signal.
  Blend left out of the live ensemble (not independent; RW-hard). Commit 69328b6.
- Suite **251 pass**.

Iteration 40. **Breakeven spread widening (carry cushion).**

- `credit_total_return` now emits `breakeven_spread_bp` per index = total_return /
  duration × 100 — how far OAS can widen over the horizon before the 12m total
  return turns negative. Shown on the dashboard Total Return panel. Live: HY
  +139bp, IG +46bp. 1 test. Commits 70b61f4 (macro) / 830702b (tcred).
- Suite **251 pass**; both repos build + pushed.

Iteration 39. **Scenario library — arbitrary stresses
→ credit stance + total-return P&L (user ask: "the true power is scenario handling").**

- `synthesis`: `MacroScenario` (rate_bp / spread_bp / loss_pp / vol_mult /
  funding_z) + named `SCENARIO_LIBRARY` (baseline, rate shock, inflation spike,
  loss-rate jump, risk-off blowout, soft landing) + `scenario_grid` → each stress
  flows to BOTH the credit stance and `credit_total_return` (which gained
  rate/spread/loss shock params). Replaced the stance-only adverse/severe block
  with this richer top-level `scenarios` in the bundle.
- TCRED: a **Scenario Analysis panel** — table of scenario → stance + HY/IG 12m
  total return, color-coded. Live: risk_off HY −7.0% / IG −18.3%, inflation_spike
  IG −17.8%, soft_landing +8.5%, rate_shock IG −7.3%.
- Suite **250 pass**; both repos build + pushed. Commits 04d9bfd (macro) /
  d8b6876 (tcred).

Iteration 38. **Loop redirected to RATES/forward
curve → credit total return (user pick). First deliverable: credit_total_return.**

- `synthesis.credit_total_return(store)`: ties the forward-curve rate forecast
  (ust_10y ensemble Δ), the credit_spread OAS forecast (Δ), and the default_cycle
  loss into a **12m expected total return** per index — carry (all-in yield) −
  duration·Δrate − duration·ΔOAS − expected loss. Durations swappable config;
  loss = charge-off proxy × multiplier. In the TCRED `credit_total_return` block
  + a **Credit Total Return panel** on the dashboard (breakdown + Δrate/ΔOAS).
  Live: **HY +5.55%**, **IG +3.21%** (IG more rate-sensitive, dur 7 vs 4). 4 tests.
- Suite **247 pass**; both repos build + pushed. Commits 77a4b86 (macro) /
  977aaef (tcred).

Iteration 37. **Credit-stance & carry-to-risk history.**

- `tcred_metric_rows` now emits `MACRO_CREDIT_STANCE_SCORE` (+ = risk-off) and
  `MACRO_CREDIT_CARRY_{HY,IG}` flat metrics, so the headline integrated credit
  call + the carry compensation accumulate one point per run day.
- TCRED: two new credit view-history panels (stance score; HY/IG carry-to-risk),
  matching the existing 10y/recession history panels. Verified live via the
  `/fred/history` endpoint after refresh.
- Suite **243 pass**; both repos build + pushed. Commits 0530811 (macro) /
  055cf6a (tcred).

Iteration 36. **Explainability — every credit read
links to its methodology + source; chart order tidied. Both repos pushed.**

- `tcred.py` `CREDIT_METHODOLOGY` → a `methodology` block in the views bundle:
  per signal (credit stance, regime, valuation, loss cycle, volatility, funding)
  a plain explanation, the paper citation+link, and the GitHub-rendered notebook
  URL.
- TCRED: a tiny muted `DocLink` (ⓘ) on each credit/regime tile (hover = how it's
  computed + paper; click = the notebook), and a **"Why this stance?"** expander
  on the Credit Stance banner spelling out each component's live evidence with
  its doc link. Aesthetic preserved.
- Chart order: fan charts grouped rates-then-macro; a "Rates & Macro" section
  header delineates them from the credit section.
- Pushed: macrobot + tcred to GitHub (so the notebook doc-links resolve).
- Suite **242 pass**; both repos build. Commits dafb9d6 (macro methodology) /
  c26e4ce (tcred explainability).

Iteration 35. **Carry-to-risk metric (credit Sharpe).**

- `credit_view.carry_to_risk`: gross OAS (bp) / annualized spread vol (bp) per
  index — how much spread cushion per unit of spread volatility, combining
  credit_spread + volatility. Deliberately chosen over an expected-loss/risk-
  premium decomposition, which would have **duplicated the existing EBP model**
  (GZ excess bond premium = spread − expected default) and needs a proprietary
  PD. Non-redundant with EBP and the cheap/rich-vs-macro gap. In the TCRED
  `credit_view.carry_to_risk` block + a Carry/Risk dashboard tile. Live: HY 3.9,
  IG 5.3 (IG better-compensated per unit vol). 2 tests.
- Suite **242 pass**; ruff clean; both repos build. Commits 6ce84ef (macro) /
  b55db1b (tcred).

Iteration 34. **Credit stress scenarios — the
integrated stance under a defined shock (Stress phase).**

- `synthesis.credit_view_scenario(store, CreditShock)` + `adverse`/`severe`
  presets: apply a coherent credit shock to the baseline evidence and re-run the
  vote logic (never mutating facts). Refactored the vote logic into a shared
  `_credit_view_from_evidence`. Captures the desk tension: a spread *blowout*
  reads **cheap** (risk-on) even as losses/vol/funding turn risk-off; the net is
  what's traded. Live: baseline **NEUTRAL** → adverse/severe **RISK-OFF** (score
  +2). In the TCRED `credit_view.scenarios` block + stress-stance chips under the
  dashboard Credit Stance banner. 5 tests.
- Suite **240 pass**; ruff clean; both repos build. Commits f741863 (macro) /
  29fa6a0 (tcred).

Iteration 33. **Consolidation / code-review pass —
no correctness bugs; type-hygiene tightened.**

- Fresh-eyes correctness review of the session's ~1,400-line credit diff
  (08a0c19..HEAD): GARCH multi-step recursion, default_cycle lead/lag indexing,
  credit_spread band accumulation, `_paired_metrics` common-origin intersection,
  and credit_view vote logic all traced and **verified correct — no bugs found**.
- Type hygiene on the four new models: annotated `self.config` to the concrete
  subclass (clears the base-ModelConfig attr-defined cascade + `_optimize`
  arg-type), annotated `_optimize`'s callable + the synthetic rng, and fixed an
  object-typed-dict cast in default_cycle. Residual mypy = only the repo-wide
  `from_fred(**fetch_kw)` pattern (shared with EBP et al.).
- All session source files are ruff-clean; the remaining repo ruff errors live in
  pre-existing untouched files (ebp/nfci/yield_curve_probit). Suite **237 pass**.
  Commit 277bf80.

Iteration 32. **credit_view — the four credit signals
fused into one desk-level stance (Synthesize phase).**

- `synthesis.credit_view(store)` integrates spread cheap/rich (vs macro fair
  value), the loss-cycle direction, rates vol vs its long-run, and funding stress
  into a single **risk_on / neutral / risk_off** stance: each casts a risk vote,
  net ≥+2 → risk_off, ≤−2 → risk_on. Pure read of `regime_view` evidence (facts
  stay separate from the view); degrades gracefully on missing signals. In the
  TCRED bundle (`credit_view` block) + a **Credit Stance banner** atop the
  dashboard credit section. Live: **NEUTRAL** (rich + deteriorating losses offset
  by low vol + calm funding). 6 tests. Commits 5bd57d3 (macro) / 6b0ca19 (tcred).
- Suite: **237 pass**; ruff clean.

Iteration 31. **Rates-vol GARCH backtest — the first
new credit model to BEAT its naive bar.**

- `backtest_rates_vol` (DGS10, full history → powered): GARCH 1m-ahead rates vol
  **20.2bp RMSE vs 25.2bp** for trailing-realized-vol (−20%, n=24); 3m **13.6 vs
  14.4** (−6%). GARCH's clustering/mean-reversion genuinely adds value at short
  horizons — unlike funding_stress (loses to RW) and default_cycle (ties
  persistence). Wired into `scripts/backtest.py` (1m). Commit c53f12a.
- Note: the HY/IG vol legs remain unbacktestable here (ICE-OAS cap); only the
  DGS10-based rates leg is powered.

Iteration 30. **Backtested the new credit models for
skill + notebooks; default_cycle moved to a long-history driver.**

- **Backtests added** (`backtest_credit_spread`, `backtest_default_cycle`,
  `backtest_funding_stress` in `backtest.py`; wired into `scripts/backtest.py`).
  `_paired_metrics` scores model vs benchmark on **common origins** (a model's
  surviving origins can't be compared to the benchmark's full set); the runner
  drops underpowered concepts (n<6) from the persisted metrics.
- **Environment caveat found**: this FRED endpoint caps **ICE BofA OAS** series
  (`BAMLC0A0CM`/`BAMLH0A0HYM2`) to ~3y (~800 obs); pre-2023 daily windows return
  0 rows. DGS10/VIX/DCPF3M/DTB3/BAA10Y are full. So `credit_spread`/`volatility`
  (hy/ig) live fits use only ~3y here and **cannot be backtested over history in
  this environment** (n=1–2, excluded). Re-run where FRED returns full ICE history.
- **Skill verdicts (valid)**: `funding_stress` 12m CP–bill **loses to RW**
  (16.9 vs 10.0bp RMSE, n=18) — mean-reversion too aggressive in calm regimes;
  its value is the *current* stress regime, not the 12m point. `default_cycle`
  4q **≈ persistence** (0.17 vs 0.13, n=16) — a bounded cycle tracker, not a
  persistence-beater.
- **default_cycle driver swap**: HY-OAS (capped 3y → ~12q fit) → **Moody's
  Baa−10y** (`BAA10Y`, 1986+) → now fits **161 quarters**, ρ≈0.98. Honest finding:
  once the near-unit-root loss-rate lag is in, the unemployment coefficient washes
  to ≈0; credit/slope keep correct signs.
- **Notebooks** for all four new models (`docs/notebooks/credit/07–10`),
  executed with live data, scenario cells sanity-checked (notebook 08 scenario
  reframed as a credit-spread blowout: 0.83%→1.51% at 8q).
- Suite: **231 pass**; ruff clean. Commits: notebooks 45de239; backtest harness
  b30822a/0f3f455; default_cycle swap b82562d.

Iteration 29. **Funding/liquidity-stress forecast —
gap #4 completes the credit-forecast roadmap (+ credit dashboard views).**

- New `models/credit/funding_stress.py` (`funding_stress`, Brunnermeier-Pedersen
  2009): CP-bill (`DCPF3M`−`DTB3`) and SOFR-IORB (`SOFR`−`IORB`) money-market
  spreads (bp), each a mean-reverting AR(1) with a forecast path, plus a
  composite **stress z-score** → calm/normal/elevated/stressed regime. Live:
  CP-bill 13bp, z≈0, regime calm. Registered (**21 models**), `funding_spread`
  ensemble concept, and cp_bill/sofr_iorb/z in `regime_view.evidence`. 9 tests.
- **TCRED credit views shipped** (situation-monitor): new `CreditForecastsPanel`
  on the Forecasts page — valuation tiles (HY/IG OAS cheap/rich vs macro fair
  value, default rate + direction, rates/HY vol, funding stress), HY/IG OAS fan
  charts with fair-value reference lines, default-cycle / vol / funding-spread
  paths, and credit view-history. Verified live against the running backend.
- **tcred.py fix**: single-model concepts now keep their own forecast band in
  `tcred_views.json` so the credit fans render an uncertainty band.
- **Credit-forecast roadmap COMPLETE** (4/4): spreads ✅, default cycle ✅,
  volatility ✅, funding stress ✅. Remaining credit gap needs proprietary data:
  rating-migration / fallen-angel matrices (user plug-in) and recovery/LGD.
- Suite: **231 pass**; ruff clean. macro commits 64b3a24/8e04df1/dda427c/752b4fd;
  tcred commits 19b564c/a85e11b.

Iteration 28. **Volatility forecasts (rates MOVE-
proxy + spread vol) — gap #3 of the credit-forecast roadmap.**

- New `models/credit/volatility.py` (`volatility`, Bollerslev 1986 GARCH(1,1)
  with variance targeting): conditional-volatility forecasts for **rates vol**
  (DGS10 daily changes, a free MOVE-index proxy), **HY spread vol**, and **IG
  spread vol** (OAS daily changes). Gaussian quasi-MLE over (α,β) via scipy
  Nelder-Mead with a numpy grid fallback; multi-step forecast mean-reverts to
  the unconditional variance at rate (α+β). Reports **annualized vol in basis
  points** (σ_daily·√252·100). Emits `{tag}_h{0,1,3,12}` + `_uncond` +
  `_persistence`.
- Why: credit is structurally short vol; carry/convexity sizing needs the
  second moment, which the suite previously never forecast.
- Wired: registered (now **20 models**), three ensemble concepts (`rates_vol`,
  `hy_vol`, `ig_vol`) → `tcred_views.json` chart paths, and current rates/HY/IG
  vol + rates-vol persistence in `regime_view.evidence` (→ TCRED tiles).
- Reproduction = GARCH persistence (α+β) recovery on a simulated GARCH process
  (tol 0.05). 7 tests.
- Suite: **221 pass**; ruff clean. Credit-forecast roadmap now 3/4 done
  (spreads ✅, default cycle ✅, volatility ✅); remaining: rating-migration /
  fallen-angel + funding-liquidity (SOFR-OIS / repo / XCCY basis).

Iteration 27. **Default / loss-cycle forecast —
the credit-cycle timing call (gap #2 of the credit-forecast roadmap).**

- New `models/credit/default_cycle.py` (`default_cycle`, Duffie-Saita-Wang 2007
  intensity-with-covariates, aggregate analogue): forecasts the path of an
  aggregate realized loss/default rate via a **persistent logit hazard**
  z_t = logit(d_t) = c + ρ·z_{t-1} + β'·x_{t-k}, drivers x = (HY OAS, 2s10s
  slope, unemployment) leading by k=1 quarter. The logit link bounds the rate;
  the lead structure means steps h≤k use *observed* drivers (free forecast),
  beyond that they're held. Emits `default_rate_h0..h8` (%, with asymmetric
  expit bands) + `default_rate_4q_change` (peak/trough direction signal).
- Target = Fed business-loan charge-off rate (`CORBLACBS`, free public
  loss-cycle proxy); `loss_series` is swappable for a proprietary Moody's/S&P
  speculative-grade default rate with no code change.
- Wired: registered (now **19 models**), `default_rate` ensemble concept →
  `tcred_views.json` chart path, and current rate + 4q forecast + 4q change in
  `regime_view.evidence` (→ flat TCRED metrics + dashboard tiles).
- Reproduction = logit-hazard persistence recovery (ρ̂≈0.80) gated on stress
  signs (HY β>0, slope β<0, unemployment β>0) on a synthetic DGP. 7 tests.
- Suite: **214 pass**; ruff clean on touched files. Next roadmap gap: rates &
  spread volatility (MOVE / realized).

Iteration 26. **Credit-spread forecasts (IG & HY
OAS) — the desk's core P&L variable, previously missing.**

- New `models/credit/credit_spread.py` (`credit_spread`, Collin-Dufresne-
  Goldstein-Martin 2001): forecasts IG (`BAMLC0A0CM`) and HY (`BAMLH0A0HYM2`)
  OAS as **fair value + mean-reverting valuation gap**. Fair value FV = a +
  γ'·x (contemporaneous determinants: 10y rate, 2s10s slope, VIX); the gap
  e = s − FV is an AR(1); the path s_h = FV + φ^h·e_last decays toward FV with
  Σφ^{2j}·σ² bands. Emits `{ig,hy}_oas_h0..h12`, `_fairvalue`, and `_gap`
  (the cheap/rich signal: gap > 0 ⇒ spreads wide vs fundamentals ⇒ credit
  cheap). Reproduction = AR persistence recovery (φ̂≈0.85) gated on CDGM
  determinant signs (rate < 0 < vol) on a synthetic DGP. 8 tests.
- Wired: registered (now 18 models), two new ensemble concepts (`ig_oas`,
  `hy_oas`) flow to `tcred_views.json` chart paths, and the IG/HY current OAS +
  12m forecast + fair-value gap surface in `regime_view.evidence` (→ flat
  TCRED metrics + dashboard tiles).
- **Why this build**: a credit hedge fund trades spread direction and
  cheap/rich; the suite previously only used spreads as a recession-probit
  input (EBP/GZ), never forecast the spreads themselves. Remaining top credit
  gaps (next): aggregate HY default-rate / loss-cycle forecast, and rates/
  spread volatility (MOVE).
- Suite: **207 pass**; ruff clean on touched files.

Iteration 25. **ABG downside/upside entropy —
the GDP-at-Risk feature set is complete.**

- `GDPatRiskModel.entropy(h)`: relative entropy of the unconditional GDP
  distribution vs today's conditional (both skew-t fits), split at the
  conditional median — ABG's vulnerability metric proper. Emits
  `gar_h{h}_entropy_down/_up`; `gar_h4_entropy_down` in `regime_view`
  evidence and the dashboard regime feed (70 series). Tests: identical
  distributions → 0; left-shifted/fat-left conditional → L_D ≫ L_U.
- Live: 4q downside entropy **0.088** — mildly more downside than the
  historical norm, consistent with the benign-but-tight regime readings.
- Suite green. GDP-at-Risk now ships: conditional quantiles, skew-t density,
  expected shortfall, and entropy — the full ABG toolkit.

Iteration 24. **Mariano-Murasawa in-state GDP —
built, measured, kept opt-in (split verdict).**

- `MFDFMConfig.mm_gdp_in_state` (default **False**): companion state
  [f_t…f_{t-4}], GDP as a partially observed monthly row with restricted
  [1,2,3,2,1]⊗λ_Q loadings (BM 2014 eq. 19), EM M-steps for λ_Q/σ_Q and
  within-time cross-block A/Q; GDP row demeaned per BM standardization (the
  intercept-free in-state equation requires it — found via a failing test).
  Forecasts from λ_Q'z at quarter-third months. 12 tests incl. an exact-MM
  DGP.
- **Measured (40q vintage, same harness)**: MM RMSE 170bp / MAE **76bp** vs
  bridge RMSE **151bp** / MAE 80bp — MM is better in typical quarters, the
  bridge more robust in tails (quarterly averaging damps COVID months that
  the [1,2,3,2,1] weights amplify). No clear win ⇒ **bridge stays default**,
  MM available via config with the trade-off documented here.

Iteration 23. **View-history charts on the
Forecasts page.** The TCRED metrics table accumulates one snapshot per run
day; four new history panels (reusing `FredSeriesPanel` over the `MACRO_*`
series via the existing `/fred/history` endpoint) chart how the ensemble's
calls evolve: fitted-vs-12m 10y, GDP nowcast vs GDP-at-Risk, P(recession) +
EBP, and the three forward segments. One point today; fills daily as
`run_synthesis` + the hourly ingest run. Frontend rebuilt + verified.

Iteration 22. **Weekly claims in the MF-DFM panel
— the biggest single nowcast improvement of the session.**

- `ICSA`/`CCSA` (weekly, Δlog) added to the MF-DFM panel via per-series
  monthly aggregation (`_to_monthly`: mean for weeklies, last default); the
  partial current month is kept, so the panel now extends into the *running*
  month (June 2026) and the nowcast moves intra-month as claims print.
- **Measured (40q common-origin, vintage)**: MF-DFM GDP RMSE **573 → 151bp**
  — the COVID quarters are exactly where weekly claims rescue the model — and
  it is now the **best GDP nowcaster on both RMSE and MAE** (151/80 vs SW-DFM
  277/93, BVAR 300/118). Unemployment improved 182→55bp (Sahm still best at
  11bp); inflation 59→48bp (extends its lead over the mean benchmark). GDP
  band k* tightened 3.42→3.27. Live GDP h0 ensemble: MF .55 / SW-DFM .45,
  nowcast 0.65%/q with honest band 0.35–0.94.
- Tests: 194 pass (suite count shifted with earlier test renames). Pipeline + dashboard refreshed.

Iteration 21. **Robust shrunk ensemble weights.**

- `_member_weights` (renamed from `_inverse_mse_weights`): **∝ 1/MAE²**
  (single tail quarters can't dominate the ranking) **shrunk toward equal
  weights** with γ = 20/(20+n) — short windows only gradually earn the right
  to move weights off 1/N. Exact-arithmetic test updated.
- Live weights under the robust scheme: 10y — DNS .30 / MKT .29 / AP .23 /
  ACM .18 (weighted 12m 10y 4.58%, calibrated band 4.11–5.06); unemployment —
  Sahm .81 / MF .19 (was .997/.003 under raw inverse-MSE — shrinkage keeps
  the model in the room); GDP/inflation weights similarly tempered.
- Tests: 195 pass.

Iteration 20. **Regime-spanning backtests (40q /
60 origins, through COVID + the 2022-23 hiking cycle) — several calm-window
verdicts reversed; weights now computed on common origins.**

- **Sample-selection fix**: member weights now come from *common-origin*
  metrics (`common_sample_metrics`, design tag `*_common`) — a model that
  fails wild quarters can no longer be scored only on calm ones. Benchmarks
  keep full-sample rows.
- **Reversals vs the 12q/18m window**: (1) 10y — DNS 88bp and market forwards
  90bp now both **beat the RW (96bp)** across the cycle; weights rebalanced to
  DNS .31 / MKT .30 / AP .23 / ACM .17. (2) 10y band honesty reversed:
  coverage 27%, **k\* = 5.89** — disagreement badly understates rate risk in
  regime moves; published 12m 10y band now 4.11–5.05%. (3) GDP — on the full
  common sample **SW-DFM wins (277bp) < BVAR (300) < MF-DFM (573**, COVID
  quarters dominate its RMSE); earlier MF "win" was a transient-fetch n=30
  artifact. (4) Inflation — MF-DFM **beats the mean** over 40q (54 vs 63bp).
  (5) Unemployment — Sahm last-print dominates in shocks (11bp vs >100).
- Calibration (full windows): gdp k* 3.42, inflation 2.19, unemployment 1.21,
  ust_10y 5.89 — all auto-applied through views/bundle/dashboard.
- Open consideration: RMSE weights are COVID-tail sensitive (MF's MAE is much
  closer); robust (MAE/trimmed) weighting is a candidate refinement.

Iteration 19. **Improvement-plan step 3: density
scoring + auto-calibrated bands. The improvement plan is complete.**

- All four backtest harnesses expose per-origin member forecasts
  (`return_details`); new **`density_calibration`** reconstructs the live
  ensemble at every historical origin and scores the band: `coverage_raw`
  (what ±1sd actually delivered), `band_multiplier` k* (the 68th percentile of
  |error|/sd — scales the band to true 68% coverage), and closed-form normal
  **CRPS** at the calibrated width. Persisted to
  `data/forecasts/band_calibration.csv`; **`forecast_ensemble` applies k*
  automatically** (user-approved), reports it per row, and it flows through
  views/bundle/dashboard (fan-chart subtitles show "band ×k (calibrated)").
- **Measured (vintage design)**: ust_10y coverage 67%, k*=0.96 (the
  disagreement band was already honest); unemployment 67%, k*=0.88;
  **gdp_growth 25%, k*=5.68** and **inflation 17%, k*=3.32** — the macro
  nowcast members herd (shared indicators/methods), so their spread badly
  understates uncertainty. GDP t+1 honest band: **−0.6 → +2.0 %/q** (was
  0.46–0.93). Caveat: k* estimated on n=12 origins — noisy; re-estimate as
  windows lengthen.
- Tests: 194 pass (calibration math exact-checked on a known DGP; auto-
  application + no-calibration fallback).
- **Improvement plan recap**: ① BRW bias correction ✅ (−13%/−17% RMSE) →
  ② market forwards member + benchmark ✅ (forwards over-predicted; DNS beat
  what's priced) / terminal-rate anchoring ✖ (measured harmful, default off)
  → ③ density scoring + calibrated bands ✅.

Iteration 18. **Improvement-plan step 2b:
terminal-rate anchoring — built, measured, and turned OFF (negative result).**

- Implemented FOMC-dot anchoring (`FEDTARMDLR`, 3.1% as of the Mar-2026 SEP)
  for ACM/AP: the VAR attractor shifts so the long-run short rate hits the
  anchor while λ0 shifts equally — fitted curve *exactly* unchanged (tested to
  1e-10), TP absorbs the level. `fit(terminal_rate=)` + as-of fetch in
  `from_fred` (honors `end=`).
- **Measured: it backfired** — 12m 10y RMSE ACM 65→252bp, AP 49→113bp. Root
  cause: with the bias-corrected near-unit-root Φ, the unconditional mean
  (I−Φ)⁻¹μ is ill-conditioned; anchoring through it injects a large
  uncontrolled level shift into forecasts. **Default flipped to OFF**, the
  failure documented in the config docstring; the mechanism remains available
  for stationary-dynamics decomposition use. Metrics/weights remain at the
  iteration-17 (bias-corrected, unanchored) values — verified by suite +
  spot-check.
- Lesson recorded: persistence correction (step 1) and level anchoring through
  the unconditional mean are mutually incompatible; if level anchoring is
  revisited, parameterize the drift directly (e.g. local-level/shadow anchor),
  not via (I−Φ)⁻¹. Next: **step 3 — density scoring** (CRPS + band coverage).

Iteration 17. **Improvement-plan step 2a:
the market's forward curve as model #17 + the beat-the-forwards benchmark.**

- **`models/term_structure/market_forwards.py`** (`market_forwards`,
  Fama-Bliss 1987): zero estimation — today's CMT curve interpolated through
  30y (DGS20/DGS30 added so 12m-ahead 10y forwards interpolate, never
  extrapolate); `forecast()` emits `y_{n}m` at h=0..H as implied forwards
  `f(h,n) = ((h+n)y(h+n) − h·y(h))/n`. Reproduction = exact forward-
  consistency identity. Registered (17 models, 16 live), in the ust ensemble
  concepts, the forward-curve view (the "MARKET" line on the dashboard), and
  `backtest_y10`.
- **Beat-the-forwards verdict (18 origins, 12m-ahead 10y)**: RW 27.4bp ≈
  DNS 27.9 < **market forwards 32.4** < AP 49.3 < ACM 64.9. The priced curve
  *over-predicted* rates (the classic forward-rate-bias / term-premium wedge)
  — DNS beat what was priced, which is the monetizable read. 10y weights now
  DNS 0.45 / **market 0.33** / AP 0.14 / ACM 0.08; weighted 12m-ahead 10y =
  4.57%. Per-segment market-vs-model wedge visible in the forward-curve view
  (5y→10y: market 4.80 vs models ~4.6).
- Tests: 190 pass. Next: step 2b — anchor ACM/AP long-run short-rate mean to
  the market/survey terminal rate (the remaining level-anchor gap), then
  step 3 (density scoring).

Iteration 16. **Forecast-improvement plan step 1:
BRW bias-corrected factor VARs — measured −13%/−17% RMSE.**

- New `estimation.var1_bias_correct` (Kilian 1998 bootstrap-after-bootstrap
  with stationarity-guarded shrink, numpy-only) applied in **ACM and
  Ang-Piazzesi** between the VAR step and the price-of-risk recovery
  (innovations recomputed under the corrected dynamics).
  `bias_correct_var=True` by default; `validate_acm_termpremium.py` pins
  False (the NY Fed published series is OLS-based).
- **Measured (ALFRED-design 10y backtest, 18 origins)**: ACM 74.2→**64.9bp**
  (−13%), AP 59.1→**49.3bp** (−17%); DNS/RW unchanged. The literature's
  prediction confirmed; the remaining gap to RW is the *level anchor*
  (sample-mean reversion) — addressed next by market-forward anchoring
  (improvement-plan step 2). 10y weights now DNS 0.66 / AP 0.21 / ACM 0.12;
  weighted 12m-ahead 10y = 4.51%. Metrics + bundle + dashboard refreshed.
- Tests: 187 pass (estimator test: corrected φ beats OLS toward truth,
  stationarity preserved).
- Improvement plan (user-approved order): ① bias correction ✅ → ② market
  forwards as ensemble member + beat-the-forwards benchmark → ③ density
  scoring (CRPS/coverage of the bands).

Iteration 15. **Backtest coverage extended to
inflation + unemployment; knowledge filing backfilled.**

- **`backtest_inflation_nowcast`** (quarterly Δlog CPI on QE-last — the
  shared unit of MF-DFM aggregates and BVAR's tcode-5 column; SW excluded, it
  forecasts the deflator) and **`backtest_unemployment`** (quarterly-average
  UNRATE level; BVAR Δ-reconstructed; Sahm = last monthly print, which is
  what its ensemble member contributes). Shared `_mf_quarterly_target`
  extraction; both in the CLI, vintage-mode default.
- **Live (ALFRED vintage, 12 quarters)**: unemployment — Sahm last-print
  **6.8bp** < MF-DFM 8.4 < BVAR 10.3 < persistence 11.1 → unemployment
  ensemble weights now active (**Sahm 0.60 / MF-DFM 0.40**, nowcast 4.36%).
  Inflation — mean benchmark **32bp** < MF-DFM 35 < BVAR 49: short-horizon
  CPI is hard; inflation weights stay equal-weight (SW uncovered by design).
  Bundle + dashboard refreshed with the new weights.
- Knowledge base: consolidated-learnings backfilled to **15/15 filed entries**
  (background agent; see file for the per-paper filings).

Iteration 14. **Dedicated /forecasts page with
visual displays (user feedback: subpage, not tables on the busy Macro page).**

- macrobot bundle **v0.3.0**: new `tcred_views.json` — full per-concept
  ensemble *paths* (every horizon, per-model member values, inverse-MSE
  weights), forward curve with per-model forwards, regime labels + evidence.
  NaN→null JSON hygiene tested; `tcred_metrics.csv` unchanged (remains the
  history-accumulation surface).
- situation-monitor: `GET /api/macro/forecasts/views` (serves the JSON
  verbatim) + new **ForecastsPage** at `/forecasts` (nav tab between Macro
  and Private Credit): regime tiles (color-coded credit/recession/GDP-at-Risk/
  stance/curve), implied-forward-curve chart with shaded model-disagreement
  band + per-model dashed lines, and six per-concept fan charts (10y, 1y,
  GDP, inflation, policy rate, term premium) with ensemble weights in the
  subtitle. The MacroPage table panel was removed (superseded). Typechecked,
  rebuilt, backend restarted, endpoint + bundle verified.

Iteration 13. **TCRED wiring live (user-approved)
— the dashboard now shows the model suite.**

- situation-monitor side (in `~/situation-monitor`, per its own conventions):
  `backend/data/macroforecasts.py` (bundle loader, reads
  `~/macro-research/data/forecasts` — override `MACRO_FORECASTS_DIR`;
  schema-major check; idempotent upserts), hourly scheduler job
  (`macro_forecasts`), `GET /api/macro/forecasts` +
  `POST /api/macro/forecasts/refresh`, and `MacroForecastsPanel` (forward
  curve / ensemble forecasts / regime evidence with ± disagreement bands)
  mounted on MacroPage. Frontend typechecks; bundle rebuilt; backend
  restarted; endpoints verified live (69 series ingested).
- The full loop now runs: `update_forecasts` → store → `run_synthesis` →
  TCRED bundle → dashboard within the hour (or instantly via the refresh
  endpoint). Both repos have uncommitted changes.

Iteration 12. **TCRED hand-off bundle v0.2.0 —
the Surface phase.**

- Surveyed `~/situation-monitor` (read-only): it ingests flat
  `(series_id, label, category, date, value)` rows into a `metrics` table,
  with a drop-folder precedent (SIFMA). No schema change needed on their side.
- **`reporting/tcred.py` v0.2.0**: `export_tcred_bundle(store, out_dir)` →
  (1) `tcred_export.parquet` — the v0.1.0 facts table, columns unchanged;
  (2) `tcred_metrics.csv` — TCRED-native flat snapshot: ensemble point +
  model-disagreement SD per concept at 0/3/12 months, implied forward-curve
  segments, regime-view evidence scalars (TCRED upserts on (series_id, date),
  so repeated runs accumulate history); (3) `tcred_manifest.json` — schema
  version + series catalog. Wired into `run_synthesis`. Live bundle:
  **69 series** as of 2026-06-10.
- Remaining for full wiring (TCRED side, needs user sign-off per CLAUDE.md
  §7): a `backend/data/macroforecasts.py` loader reading the bundle from a
  drop folder + scheduler job + frontend panel. macrobot's side is done and
  versioned.
- Tests: 184 pass (`test_tcred_bundle.py`: artifact shapes, exact ensemble
  values, manifest/series consistency, empty-store behavior).

Iteration 11. **GDP-at-Risk completed: skew-t
density + expected shortfall (ABG step 2).**

- `gdp_at_risk` now fits the Azzalini skewed-t (μ, σ, α, ν) to the five
  conditional quantiles per horizon (minimize Σ(F(q̂)−τ)², Nelder-Mead with
  numeric CDF — ABG's "interpolating between the estimated quantiles using
  the skewed t-distribution") and emits **`gar_h{h}_es05`** (expected
  shortfall = mean of the worst 5% of outcomes) and `gar_h{h}_skew`. The
  density layer is additive — quantile rows always emit even if the fit fails.
- Validation: feeding exact N(2,1) quantiles recovers the analytic normal
  ES(5%) within 0.15 and ≈0 skew. Live (2026-06-10): 1q ES05 **−2.54%**
  (vs Q05 −0.55), 4q ES05 **−0.19%**; fitted α > 0 (right-skewed — the shape
  ABG associate with cycle peaks). `regime_view.evidence` now carries
  `gdp_at_risk_4q_es05_pct`.
- Tests: 182 pass. Remaining ABG increment (not blocking): downside/upside
  entropy.

Iteration 10. **Consolidation: 7-angle code-review
sweep over the session's ~35-file diff; 5 fixes applied, 3 risks documented.**

- **Fixed**: (1) DNS notebook fan table silently used the h=0 fitted curve
  after the multi-horizon path change (`scripts/_build_notebook_dns.py` —
  `.loc[h]`); (2) `assemble_observables` (SW) gained the same quarter-start
  timing-honesty guard as DFM/BVAR (latent leakage under `end=` truncation);
  (3) MF-DFM drops zero-variance panel columns before z-scoring (inf guard);
  (4) latest-run selection consolidated into shared `views.latest_runs`
  (was 4 copies); (5) `VintageStore` hoisted out of the update loop.
- **Accepted risks (documented, not fixed)**: forecast store `append()`
  rewrites the whole file — fine now, revisit (partitioned parquet) if the
  store passes ~100K rows; `recession_ensemble.from_fred` refits its 4
  components already run standalone in the same update (cached fetches,
  seconds); `scenarios/{report,ccar}.py` pivots assume single-horizon frames —
  safe with `simulate()` output, would break on `forecast()` frames.
- Refuted by verification: kalman_loglik reparametrization (identical
  algebra), QR-IRLS weight "explosion" (eps-bounded), equal-weight fallback
  for unbacktested ensemble members (by design).
- Tests: 180 pass; mypy/ruff clean on all touched regions.

Iteration 9. **GDP-at-Risk (ABG 2019 "Vulnerable
Growth") — model #15, the severity companion to recession probability.**

- **`models/credit/gdp_at_risk.py`** (`gdp_at_risk`): quantile regressions of
  1q/4q-ahead average annualized GDP growth on (current growth, NFCI), per ABG
  AER 2019. New shared numpy-only estimator
  `estimation.quantile_regression` (Koenker-Bassett pinball loss via IRLS).
  Paper note `knowledge/papers/adrian-boyarchenko-giannone-2019.md`;
  consolidated filing at 6 entries (+2 stale open questions retired).
- **Reproduction**: synthetic location-scale DGP — QR recovers the analytic
  quantile slopes `β + γσz_τ` with max error **0.024 vs tol 0.15**.
- **Live (2026-06-10, 212 quarters 1973→)**: the paper's signature asymmetry
  reproduces on real data — NFCI slope at τ=.05 is **−2.74** vs −0.58 at the
  median and **+0.52** at τ=.95; fitted Q05-path std 2.81 vs Q95 0.56 ("lower
  quantiles vary … upper quantiles are stable"). Current conditional 4q
  distribution: Q05 **+1.05%**, median 2.83%, Q95 5.69% (annualized) — benign
  downside tail under today's loose financial conditions.
- Wired into `regime_view.evidence` (`gdp_at_risk_4q_q05_pct` / `_q50_pct`);
  registered (16 models, **15 run live**, only DD needs user data). Next ABG
  increments: skew-t smoothing → downside entropy / expected shortfall.
- Tests: 180 pass.

Iteration 8. **True real-time (ALFRED vintage)
backtests.**

- `from_fred(vintage=…)` on MF-DFM / SW-DFM / BVAR forwards the ALFRED
  as-of-date snapshot (the data layer already supported it);
  `backtest_gdp_nowcast(vintage=True)` is now the default in
  `scripts/backtest.py` (`--no-vintage` for the old design). Metrics carry a
  `design` column ("vintage"/"pseudo"); Treasury yields are never revised so
  the 10y backtest is inherently "vintage".
- Forecast extraction generalized: when a GDP release was delayed (the
  Q3-2025 vintage gap), the target quarter sits deeper in the path — the
  harness now picks `GDPC1_h{k}` by quarter arithmetic instead of assuming
  `_now`/`h1`.
- **True real-time results (2026-06-10, 12 quarters)**: GDP nowcast RMSE —
  MF-DFM 42bp ≈ mean benchmark 42bp < SW-DFM 43bp (n=8; some vintage
  snapshots break its balanced panel) < BVAR 52bp. Vs pseudo (39bp), data
  revisions cost the MF-DFM ~3bp, and over this *calm* window the
  sophisticated nowcasts only tie the unconditional mean — their value is
  concentrated in turning points (consistent with BM2014). Honest weights now
  in `backtest_metrics.csv`: GDP h0 ≈ 0.51/0.49 MF-vs-SW-DFM; the 10y
  weights (DNS 0.73) are unchanged.
- Tests: 175 pass (incl. vintage-param forwarding to the FRED fetch).

Iteration 7. **Backtests + performance-weighted
ensembles — the ensemble now listens to the evidence.**

- **`src/macrobot/backtest.py`** (+ `scripts/backtest.py`): pseudo-real-time
  harness (refit with `from_fred(end=t)`, score vs realized; final-vintage
  data, so revisions aren't replayed — ALFRED is the future upgrade).
  Two harnesses: mid-quarter **GDP nowcast** (vs historical-mean benchmark)
  and **12m-ahead 10y yield** (vs random walk). Metrics persist to
  `data/forecasts/backtest_metrics.csv`.
- **Leakage bug found & fixed**: FRED dates quarterly series at the quarter
  *start*, so truncated samples leaked the target quarter's GDP into
  SW-DFM/BVAR rows built from 2 months of indicators (BVAR "scored" an
  absurd 9bp RMSE before the fix). `from_fred` in both models now drops
  quarter rows the raw data doesn't cover. MF-DFM was immune (monthly
  reindex). Also: the static DFM's `_now` actually targets the *previous*
  quarter (balanced-panel dropna) — its q-forecast is `h1`; documented.
- **Honest results (2026-06-10)**: GDP nowcast RMSE — **MF-DFM 39bp** <
  SW-DFM 41bp < mean 42bp < BVAR 60bp (the BM2014 build is the best
  nowcaster). 10y 12m-ahead — **DNS 27.9bp ≈ RW 27.4bp**; AP 59bp, ACM 74bp
  (Duffee's lesson: ACM is the decomposition tool, not the point forecaster).
- **`forecast_ensemble(…, metrics=…)`**: inverse-MSE weighted mean wherever
  every member of a (concept, horizon) group is covered (else equal-weight
  fallback so new models are never zero-weighted); per-member `weight` column.
  Live: 10y view = DNS 0.73 / AP 0.16 / ACM 0.10; GDP h0 = MF-DFM 0.53 /
  SW-DFM 0.47. `run_synthesis` auto-loads the metrics CSV.
- Tests: 174 pass (evaluate loop skip/retry semantics; exact weighted-mean
  and equal-weight-fallback arithmetic).

Iteration 6. **The ensemble forward rate curve —
the user's headline artifact.**

- **Curve models emit full paths**: ACM / DNS / Ang-Piazzesi `forecast()` now
  prices the curve at *every* step h=0..horizon (h=0 = current fitted curve)
  instead of a single terminal snapshot — `y_{n}m` (+ `erate`/`tp` for
  ACM/AP) per (maturity, month-ahead). The pricing recursion is
  horizon-independent so the path is essentially free. ACM's default
  `report_maturities` gained 3m so it participates in the front segment.
- **`synthesis.forward_curve(store)`**: implied forwards
  `f = (n2·y2 − n1·y1)/(n2−n1)` per segment (3m→1y, 1y→5y, 5y→10y) from each
  model's h=0 fitted curve, with a cross-model `__ensemble__` mean ± 1-sd
  *model-disagreement band*. Surfaced in `run_synthesis` + CSV
  (`synthesis_forward_curve.csv`).
- **Live (2026-06-10)**: 3m→1y **3.90% ±10bp** (ACM 3.94 / AP 3.76 / DNS
  3.99), 1y→5y **4.33% ±14bp** (AP the dove at 4.13), 5y→10y **4.58% ±3.5bp**
  (tight cross-model agreement at the long end). The rates concepts
  (`ust_1y/5y/10y`, `tp_10y`, `erate_10y`) now carry the full monthly forecast
  path in the ensemble view as well.
- Tests: 170 pass (forward-curve arithmetic exact-checked; ACM path identity
  holds per (maturity, horizon)).

Iteration 5. **Smets-Wouters runs live —
all 14 models now in the pipeline, zero skipped.**

- **`SmetsWoutersModel.fit_observables(df)`**: Kalman-filters the 7 SW
  observables (at the calibrated 1966-2004 posterior-mean parameters — no live
  re-estimation) to the current state; **`forecast()` now emits the
  data-conditional path** of all 7 observables (h=1..H quarters) with bands
  from the propagated forecast-error covariance, alongside the old IRF
  diagnostics. **`from_fred`** assembles the observables (moved from
  `scripts/estimate_sw.py` into the module; the script now imports it) and
  conditions on 1966→present.
- Live (2026-06-10): SW says FFR 3.51% (annualized) next quarter → 4.69% by
  h8; dy ≈ 1.0%/q (per-capita, pulled toward its 1966-2004 trend — the gap vs
  the nowcasters is now *visible* in the ensemble). **GDP t+1 ensemble = 4
  models** (BVAR 0.36 / SW-DFM 0.64 / MF-DFM 0.79 / SW 1.00 → 0.70 ±0.23 %/q);
  policy-rate concept has the SW path next to the Wu-Xia stance level.
- Caveat documented in `ensemble.py`: SW dy is per-capita growth (~0.1-0.2pp
  below total GDP growth); kept in the same concept deliberately.
- Tests: 168 pass (new `test_sw_conditional_forecast_path` — finite paths,
  monotone band widening, diagnostics-only when unconditioned).

Iteration 4. **News automated in the pipeline +
Wu-Xia live again.**

- **`forecasts/vintages.py` — `VintageStore`**: append-only, timestamped CSV
  snapshots of model input panels under `data/forecasts/vintages/`.
- **Generic news hook in `update_forecasts`**: any model exposing
  `vintage_frame()` + `news()` (currently the MF-DFM) automatically gets its
  nowcast revision decomposed against the previously stored vintage; the
  report lands in `UpdateSummary.news` and prints in the run summary. News is
  best-effort (failures recorded in `skipped`, never abort the run).
  `update_forecasts` also gained `registry=`/`vintage_store=` params for
  isolated testing. Verified live: second back-to-back run prints the news
  block with zero revision/residual (no new data between runs — correct).
- **Wu-Xia fixed**: `WUXIASHADOWRATE` is gone from FRED and the Atlanta Fed
  file is behind an HTML wall, so `from_fred` now tries FRED and falls back to
  the SRTSM identity shadow ≡ FFR above the ELB (exact in the current regime;
  understates easing during ELB episodes — `Panel.source` records provenance).
  Live: shadow 3.64% = FFR, stance "tight", gap 0. **All 13 live-capable
  models now run end-to-end** (only SW lacks a live builder).
- Tests: 167 pass (`test_vintages.py`: store roundtrip + dummy-model hook).

Iteration 3. **MF-DFM extended: CPI + UNRATE
nowcast targets and the BM news decomposition.**

- `forecast()` now also emits **`CPIAUCSL_q_now/_h{k}`** (quarterly inflation =
  sum of observed-plus-predicted monthly Δlog) and **`UNRATE_q_now/_h{k}`**
  (quarterly-average level rebuilt from the last raw print + cumulated Δ
  forecasts). Both are wired into the ensemble: inflation t+1 is now BVAR 1.30
  vs MF-DFM 0.95 → **1.12 ±0.18 %/q**; unemployment gets a 2-member h0
  ensemble (Sahm level + MF-DFM nowcast 4.30%).
- **`MixedFrequencyDFM.news(previous_vintage)`** — BM 2014 eq. (17): per-series
  *news* (released value − model expectation under the old vintage) and its
  contribution to the GDP-nowcast revision, via single-release conditioning
  with the non-additivity residual reported explicitly (exact for single-series
  releases, which is the common intra-month case). Live demo correctly
  attributed the only fresh print (T10Y3M) with zero residual. Not yet
  automated in the update pipeline — needs per-vintage panel persistence
  (next).
- New internals: `_smooth_factors` (fixed-parameter smoothing of arbitrary
  vintages), `_project_factors`, `_filled_monthly` (observed-else-predicted
  panel). 9 tests in `test_mf_dfm.py` (165 total).

Iteration 2. **Bańbura-Modugno mixed-frequency
ragged-edge EM-DFM landed** — the standing-directive #1 (real-time nowcasting)
build:

- **`models/nowcasting/mf_dfm.py`** (`mixed_frequency_dfm`): EM estimation of a
  monthly DFM with *arbitrary missing data* (BM 2014, JAE) — ragged edges from
  publication lags and short-history series are handled natively by a new
  shared missing-data **Kalman filter + RTS smoother with lag-one covariances**
  (`estimation.kalman_smoother`), selection-matrix M-step updates, quarterly
  GDP via a bridge on smoothed monthly factors. Nowcast updates whenever any
  monthly indicator prints; emits `GDPC1_now` (current incomplete quarter) +
  `GDPC1_h{k}` with bands.
- **Reproduction**: BM2014 Table 1 Monte Carlo (r=1, n=50, T=100, 25% random
  missing) — our trace R² **0.939 vs paper 0.93** (tol 0.05); stationary
  burn-in on the factor draw was essential. Paper note:
  `knowledge/papers/banbura-modugno-2014.md` (consolidated-learnings updated,
  5 papers filed).
- **Live (2026-06-10)**: 12-series monthly panel 1960+ (798 months), bridge
  R² 0.676; Q2-2026 nowcast +0.73%/q (≈2.9% ann.). Now in the registry and the
  `gdp_growth` ensemble concept: horizon-0 ensemble = MF-DFM 0.73 + SW-DFM 0.55
  → 0.64 ±0.09; t+1 adds BVAR (3 models, 0.60 ±0.18).
- macOS note: Apple Accelerate LAPACK raises spurious FP warnings inside
  `slogdet`; silenced locally in `kalman_smoother` with a comment.
- Next nowcasting increments (not yet built): full Mariano-Murasawa restricted
  loadings (GDP in-state), **news decomposition** of nowcast revisions per
  release (BM eq. 17 — the data-surprise attribution), inflation/unemployment
  as additional bridge targets.

Earlier today (iteration 1). **Full model suite registered in the live pipeline +
per-variable cross-model forecast ensemble landed.** Standing user directive
(2026-06-10): (1) best-possible nowcast of key model inputs, (2) audit unused /
improvable models, (3) per-variable ensemble views (rates / GDP / unemployment /
inflation) showing each model's forecast and bands. User is a credit investor —
forward-rate-curve accuracy and speed of adaptation are paramount.

Today's increment:

- **Registry gap closed**: `register_defaults()` previously registered only 3
  of 14 models (ACM, EBP, SW) — the live `update_forecasts` never ran the rest.
  Now all 13 non-firm-panel models are registered; 11 run live end-to-end
  (verified 2026-06-10 against FRED).
- **`RecessionEnsembleModel.from_fred`**: the headline recession ensemble can
  now build its four components (Sahm / YC-probit / EBP / NFCI) live, so it
  finally lands in the store (previously `regime_view` preferred it but the
  pipeline could never produce it). A failed component is dropped, not fatal.
- **`synthesis/ensemble.py` — `forecast_ensemble()`**: maps heterogeneous
  per-model variables (`y_120m`, `dy`, `GDPC1`, `GDPC1_h{h}`, …) onto shared
  concepts in common units on a monthly-horizon axis (quarterly steps land on
  months 3, 6, …; Δlog members ×100). Output: each model's point + own band
  (`kind="member"`) plus a cross-model mean ± 1-sd dispersion row
  (`kind="ensemble"`, `model_id="__ensemble__"`) wherever ≥2 models overlap.
  Surfaced in `scripts/run_synthesis.py` (prints + writes
  `data/forecasts/synthesis_ensemble.csv`). Live first cut (12m ahead):
  10y UST ensemble 4.61% (ACM 4.72 / AP 4.66 / DNS 4.47, sd 11bp); 1y 4.00%
  (sd 18bp); P(rec 12m) 0.125 (EBP 0.07 / NFCI 0.09 / YC 0.22).
- **Known gaps found in the live run**: `wu_xia_shadow_rate` fails — FRED
  rejects `WUXIASHADOWRATE` (400); needs the Atlanta Fed file as a source
  instead. SW is skipped by the live update (no `from_fred` — estimation is a
  script, not a builder), so the GDP/inflation concepts currently ensemble
  BVAR + DFM only.

Previous update (2026-05-31): **All flagged second-tier models landed + fully
wired into the synthesis layer.** Fourteen reproduced priority models, with
the synthesis layer now consuming signals from every one of them:
- `cross_model_coherence` runs five pairwise checks (short-rate level,
  curve slope, stress sign, DNS-vs-ACM curve agreement, **AP-vs-ACM
  expected-rate agreement**).
- `regime_view` surfaces the full evidence stack — EBP, real FFR, recession
  probability (ensemble-preferred, EBP-fallback), curve slope, NFCI z-score,
  ensemble component agreement + per-component probabilities, **Wu-Xia
  shadow rate + implicit-easing gap + stance label, AP macro-anchored
  10y expected rate + term premium**.

Today's last increment is the remaining two second-tier builds + their
synthesis wiring:

- **Wu-Xia shadow rate**: thin wrapper around the Atlanta Fed's published
  monthly `WUXIASHADOWRATE` series (we don't rebuild the SRTSM ourselves —
  marginal value vs the published series is small). 5-bucket stance classifier
  (`accommodative_zlb` / `accommodative` / `neutral` / `tight` / `very_tight`),
  shadow-vs-FFR gap quantifying implicit easing during ELB regimes, and the
  right policy-stance input for scenarios that take rates back to the floor
  (e.g. CCAR-SA-2026).
- **Ang-Piazzesi macro-finance ATSM**: extends the ACM 3-step linear-regression
  estimator to a **mixed-factor state** (observed macro factors alongside
  latent yield PCs). Produces a joint state representation of macro and rates
  where the long end is anchored to inflation and real activity rather than
  drifting on pure-latent dynamics. On synthetic data: fit RMSE well under the
  25-bp target, decomposition identity holds to 1e-8 per (date, maturity),
  macro-variance-share at longest maturity is a plausible finite number.

Earlier today: synthesis wiring (DNS-vs-ACM in `cross_model_coherence` +
recession ensemble in `regime_view`) + NFCI as the first second-tier model.

1. **DNS-vs-ACM curve agreement** wired into `synthesis/cross_model_coherence`
   as a 4th check (the live spot-check shows DNS and ACM agree at corr 0.9996
   on fitted 10y; the synthesis layer now reports this as a continuous
   facts-vs-model integrity signal with a 25-bp default tolerance).
2. **Recession-probability ensemble** wired into `synthesis/regime_view`:
   when the `recession_ensemble` model is in the store, `regime_view` uses
   the ensemble probability as its recession-risk source (`recession_risk_source
   = "ensemble"`) and surfaces per-component agreement in `evidence`; falls
   back gracefully to EBP-only when the ensemble isn't available.
3. **NFCI** (Brave-Butters 2011 / Brave-Kelley 2017) added as a second-tier
   model: regime classifier + one-variable recession probit; auto-slots into
   the recession ensemble as a 4th methodologically-independent component
   (NFCI's 105 inputs barely overlap with EBP/YC-probit/Sahm).

**Five new models landed earlier in the session**: TIPS Breakeven Decomposition
(AACM 2016 — inflation companion to ACM), Bayesian VAR with Minnesota prior
(Litterman 1986 — workhorse macro forecaster), Sahm rule (real-economy
recession indicator), Estrella-Mishkin yield-curve recession probit, and the
**recession-probability ensemble** that combines those two new probits with
the existing GZ-EBP probit (now extended to also include NFCI).

The recession-ensemble layer is the headline addition: three methodologically
independent recession signals (real-economy = Sahm on UNRATE, rates = probit on
10y-3m, credit = probit on EBP) averaged into a single probability, with the
cross-component standard deviation surfaced as the *disagreement* signal a desk
actually uses for decision-making.

**Earlier today: three models landed** — nowcasting
(Stock-Watson DFM), single-name credit risk (Bharath-Shumway naive DD), and a
yield-curve cross-check on ACM (Diebold-Li DNS).

The DNS increment: two-step Diebold-Li 2006 with fixed λ=0.0609 — per-date
cross-sectional OLS for level/slope/curvature, then AR(1) on each factor for
forecasting. Live on the FRED CMT curve (1990-now, 437 monthly obs): in-sample
fit RMSE **5.0 bp** across maturities 1-120m; AR(1) persistence φ = 0.984 /
0.978 / 0.952 (level/slope/curvature) matching Diebold-Li; latest factor
reading shows level 4.65%, **slope −0.93pp** (inverted by ~93bp), curvature
−0.72. The headline cross-check: DNS-vs-ACM fitted 10y yield correlate at
**0.9996** over 437 obs — two methodologically very different rate-curve
models (3 fixed-loading NS factors with no no-arbitrage vs 5 PCA factors with
affine-pricing recursion) converge on essentially the same fitted curve, which
is a strong signal of underlying data integrity.

**Two new model families landed earlier in the day**: nowcasting
(Stock-Watson DFM) and single-name credit risk (Bharath-Shumway naive DD).
Phase 4 (stress engine → reporting → cross-model synthesis) remains feature-
complete; the new pieces fill the two biggest remaining gaps for a buy-side
credit/rates desk: real-time current-quarter macro inputs and per-firm default
ranking. (1) `src/macrobot/models/nowcasting/dfm.py` — static-PCA DFM with
VAR(1) factor dynamics + OLS bridge equation. Live run on a 12-series quarterly
FRED panel (1960-now): K=3 factors explain 73% of standardized-panel variance;
bridge R² = 0.88 on GDP-growth Δlog; nowcast on latest quarter matches realized
Δlog within ~15bp; factor loadings cleanly separate real-activity / prices /
monetary regimes. (2) `src/macrobot/models/credit/distance_to_default.py` —
closed-form naive Bharath-Shumway DD on a user-supplied firm panel
`(equity, equity_vol, debt_face, equity_return_lag)`. AUC ≈ 1.0 on a synthetic
stressed-vs-healthy cross-section; ranks names by EDF with portfolio summary
stats. No live data source — single-name fundamentals aren't free; users wire
their own panel. Twelve new tests pass; both paper notes filed under
`knowledge/papers/`._

---

## 1. Where we are

Three priority model families are implemented and pass offline tests. The package layout,
data layer, forecast store, update pipeline, reporting boundary, knowledge base, and a
macro-modeling skill are all in place.

| Area | Status | Key files |
|------|--------|-----------|
| Package scaffold, base classes | done | `src/macrobot/{config,data/base,models/base}.py` |
| Data layer | FRED implemented; Treasury/BLS/BEA/FRED-MD stubs | `src/macrobot/data/*.py` |
| **ACM term structure** (rates) | reproduced — 10y TP corr 0.91 vs NY Fed, RMSE 93bp | `models/term_structure/acm.py` |
| **Excess Bond Premium** (credit) | reproduced — 12m recession probit AUC 0.876 | `models/credit/ebp.py` |
| **Smets-Wouters 2007** (DSGE) | reproduced — canonical spec + IRFs match Figs 3–6 | `models/dsge/smets_wouters.py` |
| **Stock-Watson DFM** (nowcasting) | reproduced — 12-series K=3 explains 73% var, GDP bridge R²=0.88 | `models/nowcasting/dfm.py` |
| **Bańbura-Modugno MF-DFM** (nowcasting, ragged-edge/mixed-freq) | reproduced — BM2014 MC trace R² 0.939 vs 0.93; live bridge R²=0.68, monthly-release-responsive GDP nowcast | `models/nowcasting/mf_dfm.py` |
| **Naive distance-to-default** (credit, single-name) | reproduced — perfect AUC on stressed/healthy synthetic cross-section | `models/credit/distance_to_default.py` |
| **Diebold-Li DNS** (rates, cross-check on ACM) | reproduced — fit RMSE 5.0bp on 1990-now CMT, corr 0.9996 with ACM 10y fit | `models/term_structure/dns.py` |
| **TIPS Breakeven Decomposition** (AACM 2016 — inflation companion to ACM) | reproduced (synthetic MVP) — survey-based decomposition; identity holds to machine precision | `models/term_structure/breakeven.py` |
| **BVAR Minnesota** (Litterman 1986, workhorse macro forecaster) | reproduced — coef recovery <0.30 on synthetic VAR(2), shrinkage detectable on short samples | `models/macro/bvar.py` |
| **Sahm Rule** (real-economy recession signal) | reproduced — fires within recession episodes, AUC > 0.6 on synthetic (~0.9 on real US data) | `models/credit/sahm.py` |
| **Estrella-Mishkin yield-curve probit** (rates-based recession signal) | reproduced — negative slope coefficient, AUC > 0.6 on synthetic (~0.85 on real US data) | `models/credit/yield_curve_probit.py` |
| **Recession-probability ensemble** (Sahm + YC probit + EBP + NFCI) | reproduced — averages component probs, surfaces cross-method disagreement as decision signal | `models/credit/recession_ensemble.py` |
| **NFCI / Chicago Fed financial conditions** | reproduced (synthetic) — regime classifier + 1-var recession probit; 4th ensemble component | `models/credit/nfci.py` |
| **Wu-Xia shadow rate** (effective policy stance at the ELB) | reproduced (synthetic) — 5-bucket stance classifier + shadow-vs-FFR implicit-easing gap | `models/term_structure/shadow_rate.py` |
| **Ang-Piazzesi macro-finance ATSM** (joint macro+yields, ACM 3-step on mixed-factor state) | reproduced (synthetic) — fit RMSE within budget, decomposition identity holds, macro variance share computed | `models/term_structure/ang_piazzesi.py` |
| Small NK reference model | implemented, verified | `models/dsge/nk_small.py` |
| Linear-RE solver: numpy iterator + scipy gensys (QZ); Kalman + probit + RWMH + FEVD | done | `solvers/{linre,gensys}.py`, `estimation.py` |
| Forecast store (parquet↔CSV fallback) | done | `forecasts/store.py` |
| `update_forecasts` pipeline + CLI | done | `forecasts/update.py`, `scripts/update_forecasts.py` |
| TCRED export boundary | schema v0.1.0 (confirm with user) | `reporting/tcred.py` |
| Validation scripts (run on user machine) | written | `scripts/validate_acm_termpremium.py`, `validate_ebp.py`, `estimate_sw.py` |
| Knowledge base: 4 deep notes + consolidated filing | done | `knowledge/papers/*.md`, `knowledge/consolidated-learnings.md` |
| Macro-modeling skill (repo + portable) | done | `skills/macro-modeling-agent/` |

**Tests:** 162 offline tests pass (`tests/`, verified via `pytest` in a real
venv on 2026-06-10) — incl. 8 in `test_ensemble_view.py` (concept mapping,
unit scaling, horizon alignment, ensemble mean/dispersion, scenario filtering,
registry coverage) and 6 in `test_mf_dfm.py` (BM2014 trace-R² reproduction,
EM loglik monotonicity, ragged-edge fit, nowcast emission, real-time update
responsiveness, registration). Earlier breakdown: 26 baseline + 6 in `test_solvers.py`
+ 2 in `test_dsge.py` + 1 in `test_acm.py` + 10 in `test_scenarios.py`
+ **22 in `test_synthesis.py`** (16 prior + 6 new for AP-vs-ACM coherence
check + Wu-Xia shadow signals + AP macro-anchored decomposition surfacing)
+ 6 in `test_dfm.py` + 6 in `test_distance_to_default.py` + 6 in `test_dns.py`
+ 6 in `test_breakeven.py` + 6 in `test_bvar.py` + 8 in `test_recession_ensemble.py`
+ 6 in `test_nfci.py` + 6 in `test_shadow_rate.py` + 6 in `test_ang_piazzesi.py`.
See §4 for the runner caveat.

---

## 2. Environment notes (important for Claude Code)

This work was started in the Cowork desktop sandbox, which has **no scipy and no network**
(egress proxy blocks PyPI and data hosts). That shaped two choices you are inheriting:

- The DSGE solver has **two implementations**: a numpy matrix-quadratic iterator
  (`solvers/linre.py`, no scipy dependency, used in the original offline sandbox) and a
  scipy gensys / QZ solver (`solvers/gensys.py`, Sims 2002). `macrobot.solvers.solve_linear_re`
  auto-picks gensys when scipy is importable and falls back to the numpy iterator otherwise.
  SW / NK models import the auto-selector, so on this machine they run through gensys.
- All "reproduction vs. real data" runs (FRED, NY Fed ACM series, Fed EBP CSV, SW estimation)
  were deferred to **the user's machine**, where scipy is a pinned dependency and network +
  `FRED_API_KEY` (in `.env`) are available.

On the user's machine (where Claude Code runs) these constraints are gone: scipy is installed
via `pip install -e ".[dev]"`, `pytest`/`ruff`/`mypy` work, and the validation scripts can hit
FRED. **The numpy `.env` holds the FRED key — never commit it (already git-ignored).**

---

## 3. What "verified" means per model

- **ACM** (`acm.py`): the yield decomposition identity (fitted = expectations + term
  premium) is exact; in-sample fit ≈2bp on simulated data. **Real reproduction
  (2026-05-29)**: against the NY Fed ACM 10y term premium on 1990–2026 (436 monthly
  obs), `corr_level = 0.911`, `corr_change = 0.886`, `RMSE = 93bp`, `bias = +73bp` —
  both series in the expected [-1.3%, +5%] range, ours std 1.38% vs NY Fed 1.20%. The
  +73bp residual bias was attributed here to the CMT-vs-GSW curve difference —
  **that was wrong** (iteration 53): it is the estimation sample. See `acm_gsw`. (Pre-fix the bias was +780bp — a units bug in the Jensen
  convexity recovery; rescaled to dimensionless log-return units, see paper note.)
- **EBP** (`ebp.py`): recession-risk probit recovers the signal on synthetic data
  (AUC≈0.75, positive EBP coefficient). **Real reproduction (2026-05-29)**: on the
  Fed-published GZ/EBP series + FRED controls (1973–2024, 531 monthly obs), the 12m
  recession probit gives **AUC 0.876** (GZ paper ~0.89), with expected coefficient
  signs (EBP +1.60, slope −0.39, real FFR +0.05). Current fitted 12m recession
  probability ≈ 6.9%.
- **Smets-Wouters** (`smets_wouters.py`): solves **determinate** (spectral radius 0.97);
  gensys cross-check in `tests/test_solvers.py` agrees with the numpy iterator to ~1e-11
  on `P`/`Q`. At the calibrated SW posterior means the one-σ monetary-shock IRFs match
  SW2007 Fig 4 within calibration drift (r peak +0.18 vs paper +0.15; y trough −0.32 @ q3
  vs paper −0.30 @ q4–5; π trough −0.05 vs paper −0.075; inve trough −0.51 vs paper −0.5).
  Risk-premium shock now exhibits the correct **dual channel** (contraction through Euler,
  expansion of investment through Tobin's Q) after a coefficient correction on `b` in E7/E18
  on 2026-05-29 — see the paper note for the pre/post-fix loglik. Observables in
  `scripts/estimate_sw.py` now follow SW2007 §II.B (real wage = `COMPNFB / GDPDEF`,
  default sample 1966:Q1–2004:Q4).

---

## 4. How to run (on the user's machine)

```bash
cd ~/macro-research                 # or wherever the repo lives
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"             # pulls numpy/pandas/scipy/statsmodels/pyarrow + dev tools
export FRED_API_KEY=...             # already in .env; load it however you prefer

pytest                              # full suite (needs pyarrow for the store test)
ruff check . && mypy src            # lint + types

# Reproduction / validation (need network + FRED key):
python scripts/validate_acm_termpremium.py --start 1990-01-01
python scripts/validate_ebp.py --start 1973-01-01
python scripts/estimate_sw.py --quick      # pipeline smoke test; drop --quick for real run

# Live forecasts -> store -> TCRED export:
python scripts/update_forecasts.py
```

Test-runner caveat: the Cowork sandbox lacked `pytest`/`pyarrow`, so tests were executed by
calling the test functions directly. In a normal venv just use `pytest`. The store falls back
to CSV when no parquet engine is present, but with pyarrow installed it uses parquet.

---

## 5. Next steps (prioritized)

0. **Mixed-frequency nowcasting upgrade** (standing directive #1): replace /
   complement the quarterly static-PCA DFM with a Bańbura-Giannone-Modugno
   (2014)-style EM Kalman DFM on monthly indicators with ragged-edge handling,
   so nowcasts of GDP / inflation / unemployment update on every data release
   (t, t+1, t+2 …). This is the biggest gap vs the user's "adapt as quickly as
   possible" requirement. Also: fix `wu_xia_shadow_rate` live source (Atlanta
   Fed file, not FRED) and give SW a stored-posterior `from_fred` path so the
   structural model joins the GDP/inflation ensembles.
1. **TCRED wiring** (Phase 4 → 5 hand-off): confirm the exact export schema
   with the user (`reporting/tcred.py`, currently v0.1.0), then validate the
   hand-off artifact against TCRED ingestion at `~/situation-monitor`. With
   the synthesis layer now producing `regime_view` + `scenario_panel`, the
   hand-off has both *facts* (per-model paths from the store) and *views*
   (regime labels + coherence flags) ready to surface. `macrobot` must never
   import TCRED.
2. **Schedule** `update_forecasts` + `run_scenario` (daily/weekly) so the
   store stays current; then `run_synthesis` can be a cheap downstream
   read-only call from a dashboard.
3. **Optional stress-engine extensions** (not blocking Phase 5): (a) an
   `EBP → SW.b_shock` feedback loop so a spread blowout feeds back into the
   structural path rather than being a downstream consumer only; (b) richer
   scenario library (custom user scenarios specified in YAML / JSON);
   (c) longer/RAM-style MCMC for SW to close the residual investment-block
   gap from the 10K-iter chain.
4. **Historical shock decomposition** for SW (Kalman smoother) — FEVD is done; the smoother is
   the remaining piece for "this slowdown was demand- vs. supply-driven" narratives.
5. **TCRED wiring** — confirm the exact export schema with the user
   (`reporting/tcred.py`, currently v0.1.0), then validate the hand-off
   artifact against TCRED ingestion at `~/situation-monitor`. With all 14
   models, the synthesis layer (`regime_view` + `cross_model_coherence` +
   `scenario_panel`), and the Phase 4 CCAR engine now wired end-to-end, the
   TCRED hand-off has both facts (per-model paths from the store) and views
   (regime labels + coherence flags + ensemble probabilities + shadow stance
   + AP macro-anchored decomposition) ready to surface. `macrobot` must
   never import TCRED.

---

## 6. Repo orientation (quick map)

```
CLAUDE.md                      how we work (read first)
docs/STATUS.md                 this file — current state + next steps (read second)
docs/{ROADMAP,ARCHITECTURE,DATA_SOURCES}.md
.claude/commands/              /crawl-knowledge /add-paper /build-model /update-forecasts /stress-scenario
knowledge/                     reading-list.md, consolidated-learnings.md, papers/*.md
src/macrobot/
  data/        FRED (impl) + Treasury/BLS/BEA/FRED-MD (stubs) + transforms + curves
  models/      term_structure/{acm,dns,breakeven,shadow_rate,ang_piazzesi}.py, credit/{ebp,distance_to_default,sahm,yield_curve_probit,recession_ensemble,nfci}.py, dsge/{smets_wouters,nk_small}.py, nowcasting/dfm.py, macro/bvar.py
  solvers/     linre.py (numpy iterator), gensys.py (scipy QZ); __init__.py auto-selects
  estimation.py  probit, AUC, Kalman loglik, log_prior, rwmh
  forecasts/   store.py, registry.py, update.py
  reporting/   tcred.py, validation.py
  scenarios/   base.py + ccar.py (coordinator) + fed_ccar.py (live ingest) + library.py + report.py
  synthesis/   views.py (scenario_panel, cross_model_coherence, regime_view)
scripts/       validate_*.py, estimate_sw.py, run_scenario.py, run_synthesis.py, update_forecasts.py
tests/         test_{scaffold,acm,validation,ebp,update,dsge,solvers,scenarios,synthesis,dfm,distance_to_default,dns,breakeven,bvar,recession_ensemble,nfci,shadow_rate,ang_piazzesi}.py  (117 tests, +1 fixture)
skills/macro-modeling-agent/   the macro-modeling agent skill (+ portable .skill rebuildable)
```

## 7. Conventions reminder (from CLAUDE.md)
Reproducibility (cite paper + data vintage + a reproduction test), relentless factoring (shared
concerns in base classes/utils), assumptions as frozen-dataclass config (scenarios perturb a
copy), append-only vintage-stamped forecasts, facts separated from views, and citations carry an
exact quote.
