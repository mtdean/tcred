# Handoff: work-computer tasks and open items

> New here? Read `docs/ARCHITECTURE.md` (how everything fits) and `docs/source_reference.md` (every source) first.

This repo was built on a personal machine against public data only. The items below need desk
access (tapes, internal systems, licences) or a decision from the desk, and are the first things
to do when picking this up on the work computer. Keep this file current; it is the agent's
to-do list across sessions.

## TODO — needs the desk

- [ ] **Desk settings — answer with the sliders** (cut-off decided; weight open) (2026-12-20). The two open calls are now live choices instead of fixed
      constants: `corpcredit onepager` has a **Desk settings** card with two sliders over a precomputed grid (20 current-cycle
      runs): (1) **bad-PIK mark cut-off** 80 / 85 / 90 / 95 — sets the hard / soft split and the middle-market broad level from
      the BDC study at that cut-off (`ParameterSet.apply_bad_pik_cutoff`, `pik_study.json` `by_threshold`: broad 2.9 / 3.2 /
      3.8 / 4.6 %/yr, hard share 67 / 62 / 54 / 47 %, soft severity 0.75 / 0.54 / 0.37 / 0.21; hard rate 2.1 % throughout);
      (2) **private-credit weight** 0-100 % on the BDC reading in the starting cycle factor (scenario `current_w<pct>`: 0 =
      `current`, 50 ≈ `current_mm`, 100 = private only; today z = −0.00 / −0.52 / −1.04). Example book: loss 0.44 → 0.62 →
      0.87 %/yr across the weight; the cut-off moves broad defaults (1.4 → 2.0 %/yr) but hardly the loss (extra defaults are
      milder). CLI: `simulate --bad-pik-cutoff 85 --scenario current_w50`.
      **Decided 2026-12-20 (user): bad-PIK cut-off stays at 90** — the market's usual line for "stressed PIK", the level
      the 4.5 % middle-market anchor already counts (scale 1.0), and mid-range in the BDC data (54 % hard, soft severity
      0.37). `THRESH = 90`, `PIK_SPLIT` unchanged. **Still open: the private-credit weight** (default `current`, 0 %).
- [x] **Macro scenarios from macrobot → engine** (agreed 2026-12-20). macrobot writes
      `scenario_paths_for_corpcredit.json` (Fed baseline / severely adverse: unemployment, BBB−10y spread, GDP, 10y;
      `macro-research/scripts/export_scenarios_for_corpcredit.py`, in its daily refresh); `corpcredit macro-scenarios`
      (daily job) maps each path to a Z path — Z = 0.42 − 0.14·ΔU₄q − 0.31·spread, fitted on corp-credit's own 1986-2026
      history (R² 0.39) — and writes `data/scenarios/<name>.json` + a `_dfast_scaled` variant (×1.40 so the Fed severely
      adverse trough equals the engine's −2.79). Raw severely adverse trough −2.00: example book ES99 18.5 % vs 32.2 % under
      `severe` — the linear mapping understates tails; use `_dfast_scaled` for severity. Tail check (2026-12-20): a hinge mapping
      (R² 0.50) and a stress-quarters-only fit give milder troughs (−1.52, −1.74) than linear; the factor's worst historical
      quarter is −1.57 (2009Q2), so the gap to −2.79 is structural (Fed loss rates are harsher than 2009 through this lens), not
      a fitting flaw — linear stays, `_dfast_scaled` carries regulatory severity (comparison in `macro_scenarios_summary.json`). Run any of them with
      `corpcredit simulate --scenario data/scenarios/fed_ccar_2026_severely_adverse_dfast_scaled.json`. **On the work
      computer: copy the macrobot file across and point `MACROBOT_SCENARIOS` at it** (no network link between machines).
- [x] **Severe scenario = Fed DFAST** (desk decision 2026-12-18). `scenarios.named("severe")` now uses trough `SEVERE_DFAST_TROUGH_Z = -2.79`, fitted by `calibrate.calibrate_severe_to_dfast` (least squares on log ratios over the Fed's 2025 low / typical / high hypothetical portfolios): engine 9-quarter EL / utilised 2.40 / 4.89 / 8.45 % vs Fed 2.1 / 5.8 / 8.5 %; ~22 % one-year SG default at the trough. The old agency-based definition (11 % SG) is `severe_agency`; `depression` = trough − 0.5. **Re-run `calibrate_severe_to_dfast` and update the constant whenever PD / LGD parameters, CCFs or the Fed portfolios change** (each new Fed methodology year).
- [ ] **Internal grade → agency rating map.** The engine's PD term structure is keyed to agency
      symbols (`reference_tables.transition_1y`, `cum_default`). Add `config/grade_map.json`:
      `{"internal_scale": "<name>", "map": {"1": "BB", "2": "BB-", ... }, "notes": "..."}` and point
      `tape.schema.json` `rating` at it. If the desk scale is PD-based rather than symbol-based, map
      grade → 1-year PD instead and let the engine back out the agency bucket. Owner: desk.
- [ ] **Desk tape SchemaMap.** Write `config/tape_map.json` translating the portfolio system export
      (Allvue / WSO / Clearwater / admin portal — confirm which) into `docs/tape.schema.json`;
      load with `corpcredit tape import <file> --map config/tape_map.json`. Never commit tapes.
- [ ] **Which BDCs / loan funds matter most** for the sponsor factor and for Tier B priority.
      Default today: all 197 BDCs and ~250 N-PORT loan funds, equally weighted.
- [ ] **Licensed feeds available at work** (`docs/research/vendor_landscape.md`): Bloomberg Data License (DLEN private direct lending, BVAL loans), S&P Loans Pricing / LoanX, Morningstar LSTA constituents, KBRA DLD, Octus / 9fin, Moody's DRD, SOLVE, Intex. Also register for European DataWarehouse (free for investors). For each one that exists, add a `Source` under `sources/` behind an env
      flag so the public pipeline keeps running without it.
- [ ] **Credit agreements and covenant data** for the book (covenant type, headroom, cov-lite
      flag) — feeds the LGD cov-lite haircut and the EAD revolver logic. Public template: `edgar_covenants.extract_covenants` runs on any credit agreement text (desk PDFs → text → same extractor) and writes the `covenants` table.
- [ ] **Sponsor list and borrower-group mapping** for the desk's names (the copula's
      sponsor/borrower-group factor needs it; public data only gives free-text sponsor hints).
- [ ] **CLO positions**: decide whether `ccflows` consumes this engine's collateral loss paths
      (planned route) or CLO collateral is run as a separate tape.
- [ ] **Alert routing / scheduling** on the work box (launchd as here). Monitor: the TCRED plugin (above); JSON endpoints come from TCRED's `/api/fred/history/<series_id>` for the `CC_*` series.

## Work queue (agreed 2026-12-18; work top to bottom, update status here as each lands)

Each item: build the source / model, add tests, document it in `docs/sources.md` (URLs, gotchas, loaded counts, caveats) and here, commit.

| # | Item | Why | Status |
|---|---|---|---|
| 1 | MSLP borrowers → bankruptcy filings (`courtlistener_bk` + `models/mslp_match.py`, `corpcredit mslp-match`) | borrower-level default labels for the 2020 mid-market cohort | **done 2026-12-18**: 64 / 1,831 loans (3.5 %, lower bound); fixed MSLP date parsing |
| 2 | BDC non-accruals from the BDC data sets' XBRL footnotes (`datasets/num.tsv`) + company-level non-accrual tags | private middle-market default panel (800k loan-quarters) | **done 2026-12-18**: 4,391 flagged observations; `bdc_nonaccrual:*` series (reported FV-weighted 0.7–1.4 %); fixed BDC fair value missing before 2025Q2 and price artefacts (undrawn, currency, scale) |
| 3 | FJC bankruptcy IDB (fjc.gov, case level FY2008+) | chapter and debtor size for CourtListener matches; business-filing counts | **done 2026-12-18**: `fjc_bankruptcy`, ~234k business cases, 96 % of CourtListener cases joined, monthly `fjc_bk:*` series |
| 4 | Covenants from EX-10 credit agreements (EFTS) joined to `edgar_debt` | cov-lite flag, leverage / coverage covenant levels, pricing grids | **done 2026-12-18**: `edgar_covenants` → `covenants` table, 9,871 covenants / 5,395 agreements / 1,919 companies 2015–26; `models/covenants.py` trends + headroom in `distributions`. Next: pricing grids, EBITDA definitions, word-form levels |
| 5 | Rule 17g-7 rating histories (Egan-Jones open; KBRA headless; big three need login) | PIT transitions, ratings for `edgar_debt` borrowers (internal use only) | **done 2026-12-18 (Egan-Jones)**: 880k actions, 1-year matrix; E-J withdraws instead of D, defaults understated vs S&P — use for migration, not PD. Big three / KBRA: skipped by decision 2026-12-18 |
| 6 | Early warning: WARN notices, Connecticut UCC (Socrata `xfev-8smz`), Census BDS / BLS firm exits | private-borrower distress signals; private-firm exit rates | **done 2026-12-18**: `census_bds` firm death rates by sector × size / age 1978+; `ct_ucc` CT tax liens + UCC-1 lenders; `warn` ~52k notices from Big Local News' consolidated file |
| 7 | Pricing: JAAA daily holdings, LSTA quarterly MTM file, N-PORT SOI spreads | market-implied PD, spread-by-rating curves | **done as far as public access allows, 2026-12-18**: JAAA archived daily in `etf_holdings`. LSTA file needs a login (manual drop-in to `data/raw/lsta_mtm/`). N-PORT spreads: `distributions` uses all-in coupon − quarterly SOFR as the spread proxy; exact margins need the funds' SOI exhibits (N-CSR / N-PORT Part F HTML) — deferred |
| 8 | Aggregates: SNC appendices, Z.1 private-credit tables, US Courts F-2 | benchmarks and dashboard series | **done 2026-12-18**: `snc` Appendix B 1989–2025; Z.1 holders of corporate loans in `fred`; F-2 superseded by `fjc_bk:*`. SNC Appendix C (industry) todo |

CourtListener API token: provided 2026-12-18, in `.env` (not in git) — move it to the work computer's `.env` by hand. `courtlistener_cases` runs daily within the account limits (5/min, 50/h, 125/day). Desk data below.

## TODO — public data, no desk access needed (in priority order)

- [x] Pre-default CCF study (`models/ccf.py`, in `corpcredit distributions` → `ead.pre_default_ccf`, fitted rows `ead_ccf` / `public_revolver_12m_cohort`): 117 default episodes with a 12-month revolver pair; mean CCF 22 % (90 % CI 17–27 %), pooled 14 %, bankruptcies 24 %, vs 10 % / pooled 1 % for non-defaulters; median utilisation 27 % two years out → 53 % the quarter before default. Lower bound: draws between the last 10-Q and the petition are not observed (CCF 25 % when the gap ≤ 3 months, 13 % at 6–9 months); fully drawn facilities drop out by construction.
- [x] Petition-date revolver balances → `edgar_petition` (bankruptcy 8-K Item 2.04 + first-day declarations); CCF with drawn-at-default = petition balance: 21 episodes, mean 38 % (90 % CI 25–50 %), pooled 35 %; on 17 episodes with both, pooled 18 % at the last 10-Q → 32 % at the petition.
- [x] **Revolver CCF = 38 %** (desk decision 2026-12-18; `params.CCF_DEFAULTS`), between the public pre-default evidence (23 % last 10-Q, 38 % petition date) and the literature (39–60 %). Revisit with the desk's own draw history.

- [x] Test failure `test_small_business_pd_uses_sba_industry_and_size` fixed 2026-12-18: it was a real bug — small-business seasoning measured loan age from today's date instead of the tape's `as_of`, so the same tape gave different hazards as the calendar moved. The tape now carries `age_years` (at `as_of`) and `ParameterSet.loan_inputs` uses it. 84 tests pass.
- [x] **One-page committee summary** (2026-12-19; `models/onepager.py`, `corpcredit onepager --tape --html`): book profile; scenario table base / ttc / adverse / severe (DFAST) / severe all-defaults-hard with loss per year, 9-quarter loss, lifetime loss, ES 99, broad / hard default rates, IRR p50 / p5; top-10 ES contributors; concentration; tape-check data quality and public mark gaps; key assumptions. Example book: base 0.67 %/yr, severe 9Q 16.6 % (22.0 % all hard). ~20 s at 1,500 paths. Desk to decide: which scenarios and metrics the committee wants, and house formatting.
- [x] **Tape onboarding** (2026-12-19): `examples/tape_template.csv` + `config/tape_map.template.json` (identity map), `docs/tape_fields.md` (every field and its blank default), `corpcredit tape check` (fill rates, PD source per loan, defaults applied, hard / soft problems incl. spread units and borrower spellings, tape borrowers found in public data with holder marks vs tape marks). **First thing on the work computer with a real tape**: export → map (copy `config/tape_map.example.json`) → `tape check` → fix → `tape import` → `simulate`.
- [x] **Comparable loans** (2026-12-19; `models/comps.py`, `corpcredit comps`): BDC debt positions in the latest two quarters, borrower-level, filtered by sector (BDC industry text → ~20 sectors; tagged for ~28 % of current borrowers, shared across holders via entity_xref), lien, facility, size band; spread / mark percentiles, PIK and non-accrual shares, your spread's percentile, closest borrowers, realised 8-quarter non-accrual by spread tercile (2022–24 cohort). Example: software 1L — median 450 bp, 2.1 % non-accrual, 1.4 % realised 8q. Gaps: industry tagging (parse sector headers from the SOI HTML to lift coverage), size is a BDC-held-par proxy, spreads are cash margins (PIK not added).
- [x] **BDC schedule-heading rows** (2026-12-19): 61k BDC loan rows (16 %) carry a heading instead of a borrower ('Investments', 'First Lien Debt', 'Acquisition Date …'). `entity.JUNK_BORROWER_SQL` drops them from entity_xref, comps and the PIK study (PIK results unchanged: hard 2.12 %, broad 3.81 %). The real fix is in the BDC parser (recover the borrower from the identifier text) — still open, see the BDC parser item below.
- [x] **Entity resolution + borrower lookup + watchlist** (2026-12-19; `models/entity.py`, `models/lookup.py`; `corpcredit entities | lookup | watchlist`; daily job). 446k names → 403k entities, 17k in 2+ sources; BDC borrowers link to N-PORT 1.4k, EDGAR debt 0.7k, bankruptcy filings 0.5k, WARN 0.5k. Spot checks found single-word cores merging different firms ('Keystone Acquisition' / 'Keystone Group'), now kept apart; remaining known false-merge risk: short two-word names ('Five Star Buyer' / 'Five Star Group') and BDC industry-heading rows ('Healthcare [Member]'). **On the work computer**: put the desk's obligors in `data/watchlist.csv` (name, entity_id, note), run `corpcredit lookup` on each and pin the right `entity_id`; decide whether watchlist alerts should also go to TCRED (a `CC_WATCHLIST` panel or its alert feed) or email. Next steps: fuzzy merge review queue, LEI / CUSIP keys when a licensed feed exists, SBA names on demand.
- [x] **Two middle-market default definitions — good vs bad PIK** (2026-12-19, user: "good PIK and bad PIK and we are not always sure which is which"). `models/pik.py`, `corpcredit pik` → `data/parquet/models/pik_study.json`. BDC positions (keyed holder | borrower | lien | facility | maturity month, because the BDC loan_id changes when the rate text changes): **hard** (non-accrual) 2.1 %/yr 2022–26 (4.3 % in 2026), **broad** (hard + bad-PIK onset = PIK marked < 90) 3.7 %/yr (5.3 % in 2026). Cash-pay positions 0.5 % non-accrual in 6 quarters; PIK ≥ 90 2.4 %; PIK < 90 12–17 %. Engine: MM anchors read as broad; each MM default is hard with p 0.55 (full LGD) or soft (LGD × 0.38); good PIK hazard × 2; output reports hard and broad default rates. Effect on the example book (ttc): EL 0.44 → 0.33 %/yr, ES99 8.6 → 6.8 %; `simulate --all-defaults-hard` restores the old treatment. **For the desk**: (1) is 90 the right mark cut-off for bad PIK (85 / 95 move broad to 3.2 / 4.5 %); (2) the desk's own amendment history should replace the mark proxy — tag each PIK amendment good / bad at the time and refit `PIK_SPLIT`; (3) "distressed exit" in the outcome table includes position-key breaks (amend-and-extend changes the maturity), so read p_bad as an upper bound.
- [x] **Engine priors vs public evidence** (`corpcredit priors` → `docs/priors_evidence.md`, `data/parquet/models/priors_evidence.json`; daily job; method in `models/priors.py`). 2026-12-18 run: LGD by lien consistent with ch 11 plan estimates discounted 8 % over the recovery lag (1L 0.30 vs 0.27 n=99; ABL revolver 0.20 vs 0.15; 2L 0.55 vs 0.56; sr unsecured 0.60 vs 0.60); **subordinated LGD raised 0.75 → 0.80** (evidence 0.84, n=42). Cov-lite recovery gap 6 pts (n=26; engine +10 pts, direction confirmed). Middle-market PD: engine 3.8 % (B × 1.3) / 4.5 % (unrated 5x/2x) vs public lower bounds ~1.5 % (BDC new non-accrual flags; MSLP bankruptcies × 2.5) — kept: both exclude distressed exchanges / PIK amendments, which the private-credit indices (4–6 %) include. **Open question for the desk**: does the desk's own default definition and history support 4–4.5 % or something closer to 2–3 %? Small-business industry shape: Spearman 0.22 vs Census firm exit (weak; firm exit ≠ loan default).

- [x] CDFI Fund TLR → `loans` / `credit_events` (all six releases; cross-release status transitions still to do since org_id is masked).
- [x] Treasury SSBCI 1.0/2.0, Fed MSLP tape + MS Facilities anchors, EXIM authorizations, daily ETF holdings archiver.
- [x] Daily job installed on this Mac 2026-12-18 (launchd `com.corpcredit.update`, 02:30 daily: etf_holdings incl. JAAA, fred, edgar_events, warn; all sources on the 5th; logs in `logs/update-*.log`). Runs only while the Mac is awake: move it to an always-on machine if one exists.
- [x] Dashboards → the situation monitor (TCRED, `../situation-monitor`), decision 2026-12-18. corp-credit writes `data/dashboard_export/tcred_series.json` (`corpcredit export-tcred`, daily job; series defined in `models/tcred_export.py`); TCRED's `plugins/corpcredit.py` ingests it into eight Macro-tab panels (BDC non-accruals, private-credit default rates hard / broad, FJC business bankruptcies, WARN, SNC, Z.1 holders, credit-cycle factor incl. `CC_Z_PRIVATE` / `CC_Z_MM`, cov-lite share) under "Custom Sources"; seven `CC_*` series are also wired into TCRED's Leveraged and SMB scorecards (`backend/data/scorecard.py` specs — copy that edit too). On the work computer: copy the plugin, set `CORPCREDIT_EXPORT` in TCRED's `.env` if the repos are not siblings, restart TCRED. The Claude Data dashboard artifact (`config/dashboard_artifact.json`) is superseded — no refresh routine needed. 2026-12-20: TCRED's tracked `README.md`, `docs/INDICATORS.md` and `.env.example` describe the plugin (its `CLAUDE.md` too, but that file is git-ignored there); the macro research bot (`../macro-research`) documents corp-credit as a read-only sibling in `docs/STATUS.md` §9 and `docs/DATA_SOURCES.md`, with candidate uses (FJC ch 11 / BDC default rates as default-model targets; a macro-path → Z scenario link) not built.
- [ ] Alert thresholds in `dashboard_export.alerts` are first guesses (e.g. loan-fund holdings priced below 90 reads critical at 12 %); tune to the desk's view.
- [x] MSLP borrower names → bankruptcy matching (`mslp_match`, 64 labelled loans, 6 on the review list). UCC / WARN matching not done.
- [x] EDGAR EFTS event stream → `credit_events`; XBRL frames revolver utilisation panel → `loan_observations` (FS&Notes facility-level facts still to do).
- [x] Z nowcast (`corpcredit nowcast`, scenario `current`) and SBA/FDIC grounding checks (`corpcredit calibrate`).
- [x] Chapter 11 class recoveries → `edgar_plans` (EDGAR disclosure statements; claims-agent sites are bot-blocked). Next: CourtListener RECAP (free token) for private cases; `edgar_ds` buckets compared with the engine's LGD priors in `corpcredit priors` (2026-12-18).
- [x] Z nowcast, dashboard (`corpcredit dashboard`), distribution study (`corpcredit distributions`) with engine hooks (SBA PD by industry/size, seasoning, price-implied PD floor).
- [x] `edgar_fundamentals` → `borrower_financials`; public-company bankruptcy rates by leverage × coverage × size feed `fundamentals_pd_1y` for unrated names (×2.5 DE gross-up).
- [x] Fundamentals tag fallbacks (leverage now 29 % of company-years, coverage 49 %) and SIC codes via the financial statement data sets (`edgar_sic`); public-company bankruptcy rates by SIC-2 in the distribution study.
- [x] FS&Notes facility-level debt facts → `edgar_debt` (253k facilities, revolver utilisation panel of 70.6k facility-quarters, 2020Q1 draw n = 777).
- [ ] Remaining fundamentals gap: sum `edgar_debt` per-instrument carrying amounts into `borrower_financials.total_debt` for filers that tag only dimensioned `DebtInstrumentCarryingAmount`.
- [ ] Desk tape: once a real tape exists, re-run `distributions` logic on it (LGD by lien, seasoning, PIK → default) and compare to these public priors.
- [x] **BDC-panel backtest** (design §4 test 4; 2026-12-19; `models/backtest.py`, `corpcredit backtest` → `docs/backtest.md`, daily job). 141k performing BDC position-quarters 2021–25 run through the engine as unrated middle-market loans with their mark and PIK flag. Found: the BSL price table under-weighted private marks and bad PIK got no hard-PD uplift (AUC 0.685) → **`params.MM_MARK_PD_MULT`** (mark bucket × PIK multiplier, fades over 24 months; stable out of sample) → AUC 0.771; level TTC hard 1.9 % vs realised 1.8 %. Effect on desk tapes: middle-market loans marked at par with no PIK get ~0.3× the segment PD in year 1 (returning to the segment curve by month 24); PIK loans marked < 90 get 6–16×. Loans without a mark are unchanged.
- [x] **Move safety** (2026-12-19): `docs/WORK_COMPUTER.md` (first-day checklist), `scripts/snapshot.sh full|core` (core = parquet + irreplaceable archives, 0.7 GB, checksum verified), `corpcredit doctor` (packages, keys present without printing them, proxy / CA, network to all 18 source hosts, tables, archives, freshness, launchd, TCRED export, watchlist). Credentials in URLs are now redacted from `data/runs.jsonl` and logs (`paths.redact`; the FRED key had been logged in one error line — scrubbed). **Re-run `snapshot.sh` on the day of the move**, after the last daily job.
- [x] **Private-credit cycle reading — CORRECTED 2026-12-20.** The original reading (2026-12-19) inverted BDC position-flag
      onset rates and read −1.1 in 2026Q3. Check (optional item 1, 2026-12-20): for BDCs that report their own non-accrual
      measure, the reported share is flat at 0.7-1.1 % of fair value through 2023-2026, while position flags captured only
      5-15 % of it before 2025H2 and 58 / 72 / ~100 % in 2025Q3 / Q4 / 2026Q2 (`nowcast.flag_recall`). Filers began
      footnoting non-accruals in XBRL; existing non-accruals got counted as new onsets. **`z_private` is now built from the
      reported totals** (trailing-4Q mean, scaled so the 2022-26 average maps to Z = 0): +0.11 in 2026Q2 (flag-based −0.94),
      `z_mm` −0.06 (was −0.54). So `current_mm` and the private-credit slider now differ little from `current`. **Knock-on
      biases (open):** (a) the BDC backtest's realised outcomes are flag-based — its "2025 cohort under-predicted (4.9 %
      realised)" finding is largely the same artifact, and `MM_MARK_PD_MULT` was fitted on those outcomes (ranking across
      mark × PIK cells is still informative, levels are not); (b) the PIK study's hard rate (2.1 %/yr) and the hard share
      of broad events (`PIK_SPLIT` p_hard 0.55) mix low-recall years with catch-up years — treat as indicative until the
      desk's own default / amendment history replaces them. The flag-based series stay as diagnostics
      (`z_private_flagged_*`, `bdc_*_flagged_ann_pct`, TCRED `CC_BDC_DEFAULT_FLAGGED`).
- [ ] Models: importance sampling for 99.9 % tails, stochastic revolver utilisation (calibrate CCF to the facility-level 2020 draw-down in `distributions.ead.facility_level`), CLO handoff to ccflows.

- [x] Form NRSRO Exhibit 1 parser → `reference_tables` (2026 edition, three agencies; add older filings to `FILINGS`).
- [x] DFAST results CSV + modeled loss rates + scenario paths → `dfast` source (hand-keyed rows removed); engine benchmark on the Fed's hypothetical corporate portfolios in `corpcredit calibrate`.
- [x] SNC Appendix B, Z.1 holders of corporate loans, FJC bankruptcy IDB (2026-12-18). Remaining: SNC Appendix C by industry.
- [x] Rule 17g-7 rating histories: Egan-Jones → `rating_history` (2026-12-18). **Decision 2026-12-18: skip Moody's / S&P / Fitch / DBRS / KBRA** (account logins, terms restrict automated download; PD calibration already uses the S&P / Moody's default studies). Revisit only if the desk wants issuer-level agency histories — a licensed CreditPro / DRD feed would be the better route.
- [ ] BDC parser: borrower-name cleanup for the remaining prefixed styles. (Non-accrual from XBRL footnotes done 2026-12-18; recall is limited by filers who do not footnote — a text pass over the 10-Q SOI HTML would close it.)
- [ ] N-PORT: pull floating-rate `DBT` rows from loan funds (some filers tag loans as DBT); spread parsing from SOI exhibits for interval funds.

## Related repositories (how corp-credit fits with the rest)

| Repo | Role | Link to corp-credit |
|---|---|---|
| `corp-credit` (this) | US corporate credit warehouse + loan-level loss engine; **moves to the work computer** | — |
| `macro-research` (`macrobot`) | quant-macro research bot; stays on the user's Mac. Since 2026-12-20 it also holds the **international** corporate + household credit-cycle work: 7 public sources (BIS, IMF FSI, OECD, ECB, Eurostat, UK Insolvency Service, BoJ Tankan) + crisis databases (JST, ESRB, Laeven-Valencia), a cycle-phase model, panel local projections, a global vs local factor model and a JST crisis logit | Reads nothing from corp-credit and never imports it. Its US-free international view complements corp-credit's US private-credit reading (`z_private` / `z_mm`). Handover docs there: `docs/INTERNATIONAL_ARCHITECTURE.md`, `docs/INTERNATIONAL_SOURCES.md`; health check `scripts/check_intl_sources.py` |
| `situation-monitor` (TCRED) | the user's dashboard; downstream of both | corp-credit → `plugins/corpcredit.py` (`CC_*` series); macrobot → `data/forecasts/tcred_views.json` (key `global_credit_cycle`, no TCRED panel built yet) |

**Hand-off contracts (2026-12-20).** The files exchanged with TCRED and macrobot are checked by the stdlib-only
`handoffs` package in `../situation-monitor/handoffs` (`.venv/bin/pip install -e ../situation-monitor/handoffs`):
`corpcredit export-tcred` raises `handoffs.ContractError` before writing if TCRED would refuse the file (schema
`tcred_series/1`; mid-period dates, non-`CC_` ids, duplicates), and `corpcredit macro-scenarios` checks macrobot's file
on read. Locations resolve through `handoffs.path` (env var, else `~/.config/tcred/handoffs.toml`, else sibling
repos), so on the work computer a `handoffs.toml` with `workspace = "..."` replaces per-path env vars. Shared keys
(FRED, SEC user agent) now fall back to `~/.config/tcred/shared.env`, no longer to situation-monitor's `.env`.

If the work agent is asked about non-US credit cycles, that work lives in `macro-research`, not
here; do not rebuild it in corp-credit.

## Decisions already made (do not reopen without reason)

- Middle-market defaults = agency TTC PD scaled up and first-lien recovery cut 10–15 pts vs BSL ultimate averages; inclusive default definition (distressed exchanges, PIK amendments). See `docs/research/calibration_parameters.md`.
- `loan_key` across sources: LoanX id > CUSIP > ISIN > hash(issuer, title). BDC holdings have none of these in XBRL, so BDC↔N-PORT joins go through `borrower_key` (normalised name) until a LEI/name-matching step exists.
- Reuse `risk-tools` (hazard curves, Vasicek PIT, calibration harness) and `macrobot` (scenarios, default cycle) rather than reimplement; `ccflows` for CLO waterfalls.
