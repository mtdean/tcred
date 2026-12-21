# International credit cycles: data plan and build status

> Goal (user, 2026-12-20): give macrobot enough public data to estimate **where each major economy is in its
> corporate and its consumer credit cycle**. This file is the plan, the source inventory and the build log.
> Keep it current; STATUS.md links here. Handover guide: `docs/INTERNATIONAL_ARCHITECTURE.md`;
> per-source reference: `docs/INTERNATIONAL_SOURCES.md`.

## Why it lives in macrobot (not corp-credit)

corp-credit (`../corp-credit`) is the US corporate loan-level warehouse and is moving to the user's work
computer; macrobot stays on this machine. Country-level public macro-financial panels are macro data, they feed
macrobot's models directly, and they must still be here after the move. So international sources are macrobot
`DataSource`s under `src/macrobot/data/intl/`, cached in `data/cache/intl/` like every other source.

## What exists for free (verified 2026-12-20 from this machine)

| Source | Dataset | Countries | Freq / latest | Corporate cycle | Consumer cycle | Access |
|---|---|---|---|---|---|---|
| BIS | Total credit (WS_TC) | 48 | Q, 2026Q2 | credit to non-financial corporations (% GDP, level) | credit to households (% GDP, level) | bulk CSV zip, no key |
| BIS | Debt service ratios (WS_DSR) | 32 | Q, 2026Q2 | NFC DSR | household DSR | bulk CSV zip |
| BIS | Credit-to-GDP gaps (WS_CREDIT_GAP) | 44 | Q, 2026Q2 | private non-financial gap (Basel III buffer guide) | (same, private total) | bulk CSV zip |
| BIS | Residential property prices (WS_SPP) | 61 | Q, 2026Q2 | | real house prices | bulk CSV zip |
| IMF | Financial Soundness Indicators (FSIC) | 158 (110 at 2026Q1+) | Q, 2026Q3 | bank NPL ratio (AQ12_CFSI_PT), provisions / NPL, CRE share | household debt / income, household debt service | SDMX 3.0 `api.imf.org`, no key; needs a User-Agent |
| OECD | Timely indicators of entrepreneurship (DF_TIE) | ~25 | Q / M, 2025Q1-2026Q2 | **business bankruptcies** (the closest public proxy for corporate defaults abroad) | | SDMX `sdmx.oecd.org`, no key |
| OECD | Monthly unemployment (DF_IALFS_UNE_M), CLI (DF_CLI), house prices (DF_RHPI_ALL), household financial dashboard (DF_FIN_DASH_S1M) | 38+ | M / Q / A | CLI | unemployment, household debt, consumer credit (annual) | SDMX |
| ECB | Supervisory banking statistics (SUP), consolidated banking data (CBD2) | euro area + EU | Q | NPL ratio on NFC loans | NPL ratio on household loans | SDMX `data-api.ecb.europa.eu`; SUP is large, query by key |
| ECB | Bank lending survey (BLS), MFI interest rates (MIR), BSI loan growth | euro area + members | Q / M | credit standards and demand for enterprises; NFC lending rates | standards for house purchase / consumer credit; household rates | SDMX |
| Eurostat | Bankruptcy declarations index (sts_rb_q) | EU | Q | bankruptcies | | JSON API |
| National | BoE IADB (write-offs, credit conditions), UK Insolvency Service, RBA tables, StatCan, Japan e-Stat | 1 each | M / Q | UK / AU / CA / JP detail | UK card write-offs, AU / CA arrears | CSV / APIs (reachable) |

What is **not** free: speculative-grade default rates outside the US (Moody's / S&P), European HY spreads with
history (FRED caps ICE BofA OAS at ~3 years here), bureau-level consumer delinquency outside the US. The plan
uses bank NPL ratios, bankruptcies and debt-service ratios as the public substitutes and says so in every output.

## Cycle framework (the model to build once the data is in)

Per country × sector (households, non-financial corporations), quarterly:
1. **Leverage build-up** — credit-to-GDP level and gap (Drehmann, Borio & Tsatsaronis 2011; Basel III
   countercyclical buffer guide), real credit growth.
2. **Debt burden** — DSR deviation from the country's own mean (Drehmann & Juselius 2014: DSR is the best
   1-2 year early-warning indicator; credit gap the best 3-5 year one).
3. **Asset prices** — real house price growth / gap (households; financial-cycle co-movement per Borio 2014).
4. **Realised stress** — bank NPL ratio change, bankruptcies YoY (corporate), unemployment change (household).
5. **Lending conditions** — ECB BLS / BoE / SLOOS-type standards where they exist.

Output: a phase per country-sector (expansion / late-cycle build-up / downturn / repair) with the evidence,
plus continuous scores, exported to TCRED as a world view. Each phase rule cites its paper with a quote,
per CLAUDE.md. Reproduction targets: BIS's own published credit gaps (we read them, so the test is that our
HP-filter re-computation matches theirs), and the Drehmann-Juselius AUCs as a stylised fact.

## Build order and status

| # | Step | Status |
|---|---|---|
| 1 | `data/intl/bis.py`: WS_TC, WS_DSR, WS_CREDIT_GAP, WS_SPP | **done** 2026-12-20: ~126k obs, 48 economies, to 2026Q2 (parse ~14 s) |
| 2 | `data/intl/imf_fsi.py`: NPL ratio, provisions, RE exposure, household and NFC balance sheets (14 indicators) | **done** 2026-12-20: NPL ratio 153 countries; HH 19-47; NFC 16-34 |
| 3 | `data/intl/oecd.py`: bankruptcies, unemployment, CLI (house prices come from BIS) | **done** 2026-12-20: bankruptcies 24 countries (20 current), unemployment 40, CLI 17 |
| 4 | `data/intl/ecb.py` + `eurostat.py`: NPL by counterparty (HH vs NFC), BLS standards, bankruptcies | **done** 2026-12-20: SUP NPL 22 areas from 2020Q2 (the I7005 definition starts then); BLS 19 areas from 2003; Eurostat bankruptcy index 35 countries 2015-2026Q3 |
| 5 | Country panel: one tidy table (country ISO2, sector, concept, period, value, source) + coverage report | **done** 2026-12-20: `data/intl/panel.py`, `scripts/update_intl.py` → `data/cache/intl/panel.parquet` + `docs/international_coverage.md`. 214k obs, 2,076 series; 21 economies with ≥3 corporate and ≥3 household signal groups current |
| 6 | `models/credit/global_credit_cycle.py`: scores + phase per country-sector, with tests | **done** 2026-12-20: registered (runs in the daily refresh); 66 country-cycles non-thin; stylised 2004-12 US / Spain calls tested on a real extract |
| 7 | TCRED export (world-view payload) and docs | **data side done** 2026-12-20: `tcred_views.json` key `global_credit_cycle`; TCRED frontend panel not built yet |
| 8 | National add-ons where the panel is thin | **partly done** 2026-12-20: UK company + personal insolvencies, BoJ Tankan lending attitude (`data/intl/national.py`). Japan bankruptcies not machine-readable |
| 9 | Crisis dates, modeling tables, validation | **done** 2026-12-20: see "Ready to model" |

Country codes: ISO 3166 alpha-2 everywhere (BIS / ECB / Eurostat native; IMF and OECD ISO3 are mapped in
`data/intl/countries.py`). Aggregates keep the source's code (BIS `XM` = euro area).

## First reading (2026-12-20, full-history z-scores)

Most advanced economies read **recovery** on both cycles: credit-to-GDP below trend, debt service
below average, realised stress near normal. Exceptions worth watching:
* **US corporate — repair** (S +0.6): bankruptcies (OECD) and the bank NPL ratio (IMF) are up
  while leverage is low. (corp-credit's private-credit reading looked consistent at first, z_private −1.1,
  but was corrected on 2026-12-20 to +0.1: the jump was BDCs starting to flag non-accruals in XBRL.)
* **France corporate — downturn** (S +0.7, rising): tighter ECB lending standards and a rising NPL
  ratio; NFC debt service above its average. France household reads repair (standards +3σ).
* **Australia household — downturn** (S +0.8): rising unemployment with an above-average DSR.
* **Korea corporate, Brazil and China household — repair**: NPL ratios well above their own norms.
* **Italy household — downturn** (S +0.55, rising): tighter standards and rising NPLs.
Treat these as prompts for a closer look, not calls: z-scores against short histories (ECB NPLs
start 2020) move a lot, and carried-forward indicators make dS read 0 between releases.

## How to run

```
python scripts/update_intl.py                                     # refresh data + coverage report
python scripts/update_forecasts.py --models global_credit_cycle   # fit, store, write artifacts
python scripts/run_synthesis.py                                   # rewrite the TCRED bundle
```
**Automatic (since 2026-12-20):** `scripts/daily_refresh.sh` (weekdays 07:00) runs, before
`update_forecasts.py`: `update_intl.py --modeling`, `run_panel_lp.py`, `run_global_local.py`,
`run_crisis_logit.py`, `validate_intl.py` (~35 s; sources re-download only when their 7-day
cache expires; each step non-blocking, exit codes in logs/refresh_<date>.log). The registered
`global_credit_cycle` then reads the fresh LP pressure, and `run_synthesis.py` rewrites the TCRED
bundle. The generated docs (international_*.md, panel_local_projections.md,
global_local_factors.md, crisis_logit.md) are rewritten each run, so they show as modified in git
until committed. `panel_local_projections`, `global_local_factors` and `crisis_logit` are also registered
(2026-12-20), so `update_forecasts.py` appends their nowcasts to the forecast store (lp_*, glf_*,
crisis_p_* variables).
Outputs: `data/forecasts/global_credit_cycle_latest.csv` (every country × cycle with drivers),
`global_credit_cycle_history.csv` (all quarters), the `global_credit_cycle` key in
`tcred_views.json`, and `gcc_*` rows in the forecast store (non-thin rows only).

## Ready to model (2026-12-20)

What a cross-country model can now start from, all rebuilt by
`python scripts/update_intl.py --modeling` then `python scripts/validate_intl.py`:

| Piece | Where | Notes |
|---|---|---|
| Source panel | `data/cache/intl/panel.parquet` | 7 sources (BIS, IMF FSI, OECD, ECB, Eurostat, UK Insolvency Service, BoJ Tankan), ~215k obs; coverage in `docs/international_coverage.md` |
| Crisis dates | `data/intl/crises.py` | JST (18 AEs, 1870-2020) + ESRB (EU, monthly, 1970-2021) + Laeven-Valencia 2026 (~120 countries incl. EMs, 1970-2025; hand-saved at `data/manual/laeven_valencia_2026.xlsx`, git-ignored — re-download from the IMF site on a new machine) merged: 277 events in 122 countries, COVID-2020 flagged |
| Quarterly modeling table | `data/cache/intl/modeling_quarterly.parquet` | ~12.8k country-quarters, 64 countries, 1990- (crisis targets for 98 countries: 243 / 418 positive quarters at 1-4 / 5-12q); features lagged 1 quarter, expanding-window z (no look-ahead); crisis and continuous targets. Data card: `docs/international_modeling_data.md` |
| Long-run table | `data/cache/intl/modeling_jst_annual.parquet` | JST 1870-2020, Schularick-Taylor design |
| Validation + baselines | `docs/international_validation.md` | Schularick-Taylor reproduced (AUC 0.69 / 0.67 LOCO); household DSR AUC 0.86 for crises 1-4q ahead (Drehmann-Juselius); raw credit gap 0.71 / 0.66; baseline LOCO scores to beat |
| Descriptive phase model | `models/credit/global_credit_cycle.py` | current phase per country × cycle, daily refresh, TCRED key |

Lessons from the validation that should shape the models:
* Use the **raw** BIS credit gap (already a deviation from trend); z-scoring it loses signal.
* Use the **DSR deviation from the country's own mean** (z), not the DSR level.
* Household leverage (credit / GDP change) is the strongest medium-horizon crisis signal here
  (AUC 0.75 at 5-12 quarters); corporate leverage adds little for crisis prediction.
* Crisis events cluster (2007-09 in advanced economies, 1990s transition / EM crises) — fit
  with country-blocked splits, use JST for long-run estimation; prefer the continuous targets (NPL,
  unemployment, bankruptcy changes; 2k-8k rows, 25-46 countries) for estimation.
* Evaluate with leave-one-country-out or time-ordered splits; never random rows.

Suggested first models (not built):
1. **Built 2026-12-20** — panel local projections (`models/credit/panel_local_projections.py`,
   `scripts/run_panel_lp.py` → `docs/panel_local_projections.md`, outputs
   `data/forecasts/panel_lp_*.csv`). Bank NPL ratio, unemployment and bankruptcies at 1-12
   quarters on the build-up indicators, country fixed effects, Driscoll-Kraay errors.
   Mian-Sufi-Verner reproduced: +1 SD household credit / GDP growth → unemployment +1.0 pp
   after 12 quarters (t 3.6), NPL ratio +1.3 pp (t 5.2), bankruptcies +12 % (t 2.2); the DSR
   adds at 1-2 years; recent house price growth lowers near-term losses. Out of sample
   (2006-) the build-up indicators do not beat the outcomes' own recent dynamics as point
   forecasts, and country fixed effects hurt forecasts (country paths use a pooled variant).
   Forecasting fix 2026-12-20: country paths now drop the intercept (it carried the sample's
   post-crisis drift into every path) and split each change into build-up and momentum parts;
   tested and rejected: fixed-effects build-up on top of dynamics, JST-borrowed effects. For
   unemployment nothing beats a no-change forecast; for NPLs the no-intercept pooled LP and
   pure dynamics both beat it (relative RMSE 0.88-0.95).
   2026-12-20 additions: a boom hinge (`core_boom`: extra slope above +1 SD of household
   build-up) — steeper unemployment response in the largest booms (t 1.9 at 12q), not for NPLs;
   and the long-run JST version (`jst_lp`, 18 AEs, 1950-2020): +1 SD household loans / GDP
   build-up → real GDP per capita −2.5 % (t −3.5) and unemployment +0.36 pp (t 2.8) after 5
   years; business credit build-ups matter there too (unemployment +1.4 pp, t 6).
   Registered 2026-12-20.
2. **Built 2026-12-20** — crisis logit (`models/credit/crisis_logit.py`,
   `scripts/run_crisis_logit.py` → `docs/crisis_logit.md`, outputs
   `data/forecasts/crisis_logit_*.csv`). JST 18 AEs, crisis start in the next 2 years,
   post-crisis years dropped, country-clustered errors. Schularick-Taylor reproduced (AUC 0.68,
   0.67 in an expanding window from 1985). Country spec (household / business loans / GDP,
   house prices): AUC 0.77, OOS 0.68; adding the global credit term (other countries' average
   loans / GDP change): 0.87, OOS 0.84 — global booms dominate, business credit beats
   household credit within country. Today global credit is −2.1 SD, so the global spec puts
   every country far below the 5.7 % base rate; the country spec ranks Norway, India, China
   highest. Registered 2026-12-20.
3. **Built 2026-12-20** — global vs local factors (`models/credit/global_local_factors.py`,
   `scripts/run_global_local.py` → `docs/global_local_factors.md`, outputs
   `data/forecasts/global_local_*.csv`). Kose-Otrok-Whiteman-style world + country factors,
   estimated by ridge-penalised ALS on the cycle signals in four blocks (household / corporate ×
   build-up / stress). World stress factors peak in 2009 (household +3.6, corporate +3.0 SD),
   bottom in 2005-06 and 2015-16, rise in 2020 and 2023. The world factor explains 12-23 % of
   indicator variance on average (country factors 12-54 %); synchronisation peaked around 2010
   and is low now: current stress (France corporate, Italy / Australia household, US corporate)
   is almost entirely local. World build-up factors sit near their 2023-24 lows (−0.9 / −1.1 SD),
   turning up. Registered 2026-12-20.
4. **Done 2026-12-20** — the cycle model's build-up score B is now the LP loss pressure
   (`PanelLocalProjectionsModel.pressure()`, written to `data/forecasts/panel_lp_pressure.csv`
   by `scripts/run_panel_lp.py`; equal weights remain the fallback, `B_equal` / `B_lp` /
   `B_source` columns keep both). Crisis AUC 0.73-0.76 vs 0.57-0.66 for equal weights. Effect
   on the 2026 reading: 15 of 80 calls change, mostly expansion → recovery; Norway moves to
   late-cycle on both cycles (household credit growth and DSR). Run order: `run_panel_lp.py`
   before the cycle model (the daily refresh reads the last written pressure file).

## Next

1. TCRED panel (situation-monitor) for the world view.
2. ~~Laeven-Valencia workbook~~ done 2026-12-20 (2026 edition, saved by the user).
3. Japan bankruptcies (TSR / TDB press releases only) and Korea / China corporate stress.
4. **Done 2026-12-20** — 12 paper notes in knowledge/papers/ from full texts with verified
   quotes (Drehmann-Juselius, Drehmann-Borio-Tsatsaronis, Schularick-Taylor, JST 2013 and 2017,
   Mian-Sufi-Verner, Jordà 2005, Driscoll-Kraay, Kose-Otrok-Whiteman, Laeven-Valencia, Lo Duca et
   al., Bussière-Fratzscher); module docstrings quote them. Fixes they surfaced: LV footnotes
   (5/ on an end year = capped at 5 years, 5/ or 6/ on a name = borderline), the KOW DOI, ESRB end
   = back-to-normal date, DJ horizons (DSR best 1-10 quarters, gap 11-20). Open from the notes:
   ~~DJ-style AUCs~~ done 2026-12-20 (`credit_cycle_validation.dj_style_auc`, report §2b:
   household DSR 0.87 at h 1 → ~0.53 by h 14, the DJ shape; credit gap 0.63-0.73, flat but
   below DJ's 0.80-0.86 — EM and imported 2008 crises in our sample), ~~a recession-event
   reproduction of JST 2013~~ done 2026-12-20 (`credit_bites_back`, report section in
   docs/panel_local_projections.md: 263 peaks 1870-2008, financial recessions 3.1 pp lower than
   normal after 5 years vs ~4 in JST; one SD of excess credit −1.8 % in financial recessions (JST
   −1.9 %), −0.4 % (n.s.) in normal ones (JST −1.0 %)), ~~a Drehmann-Borio-Tsatsaronis financial-cycle filter~~ done
   2026-12-20 (`models/credit/financial_cycle.py`, `scripts/run_financial_cycle.py` →
   `docs/financial_cycle.md`; 36 countries; 60 % of crisis starts within ±3 years of a peak; most
   countries now in a medium-term contraction after 2020-21 peaks).
5. Real-time vintages: publishers serve final data only, so macrobot now saves its own weekly
   panel vintage (`panel.save_vintage`, from 2026-12-20; `load_vintage(as_of)` for real-time
   backtests once a history accumulates). Data gaps checked 2026-12-20: Japan bankruptcies (no
   scriptable source: TSR/TDB press only, SME Agency page 403, e-Stat needs an appId), Korea
   (ECOS / KOSIS need a free key — skipped by user decision 2026-12-20), China (nothing free).

## Cycle triggers (added 2026-12-20)

`src/macrobot/synthesis/cycle_triggers.py` (run: `scripts/run_cycle_triggers.py`, daily after the
world view) turns the `global_credit_cycle` phase rule into a watch list: for each country × cycle
the gap to every reachable phase change, the change in one indicator (native units) that would
close it alone (stress z-scores; LP loss-pressure drivers for build-up), how often a move that
large happened within a year, the pooled phase-transition matrix, indicator paths around past
downturn onsets, and five pre-downturn markers. Outputs: `data/forecasts/cycle_triggers_*.csv`,
generated `docs/cycle_triggers.md`, TCRED block `cycle_triggers` (Global tab, Credit Cycle Watch).
It reads the models; it does not change them.

TCRED's Global-tab heatmap shows this model's corporate / household phase as the cycle phase;
its own BIS gap quadrant is the "credit-gap clock" (`docs/cycle_views_reconciliation.md`).

