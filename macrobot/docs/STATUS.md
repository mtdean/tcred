# STATUS: current state and next steps

> Read this **second** (after `CLAUDE.md`). It is a snapshot: what exists, how to
> run it, what is known to be weak, and what to do next. The full iteration log
> (iterations 1-62 and the reasoning behind each finding) is in `docs/HISTORY.md`.
> Keep this file short: replace stale lines rather than appending.

_Last updated: 2026-12-20._

## 1. Snapshot

- **49 registered models** run live from public data (table in §3; `global_credit_cycle`, `panel_local_projections`, `global_local_factors`, `crisis_logit` and `financial_cycle` are in §9a), plus
  library-only models (`nk_small`, `distance_to_default`, which needs a user firm panel).
- **Tests:** 510 offline tests pass (`pytest`, about 59 s). `ruff check .` and `mypy src` are clean.
- **Daily refresh:** a LaunchAgent runs `scripts/daily_refresh.sh` at 07:00 on weekdays
  (it runs on wake if the Mac was asleep). The script runs `update_forecasts.py` and then
  `run_synthesis.py`, which rewrites the TCRED bundle in `data/forecasts/`. TCRED reads
  that bundle in place, so the dashboard is current once the script exits with 0. Logs go to
  `logs/refresh_YYYYMMDD.log` (kept 30 days). A warm run takes about 45 s; a cold-cache run takes about 6 min.
- **TCRED** (`../situation-monitor`) surfaces: Forecasts (Overview / Credit /
  Rates & Macro / Stress Lab / History, ABF Playbook, Consumer Watch, Household Squeeze, Fed Commentary), Private Credit
  (floating rate / coverage), ABS & Macro (consumer credit). Bundle schema
  `TCRED_SCHEMA_VERSION = 0.3.0` (`reporting/tcred.py`).

## 2. How to run

```bash
source .venv/bin/activate            # deps: pip install -e ".[dev]"
pytest && ruff check . && mypy src   # offline; tests never touch data/forecasts (conftest)

scripts/daily_refresh.sh             # what the schedule runs: update + synthesis + bundle
python scripts/update_forecasts.py --models bvar_minnesota   # one model
python scripts/backtest.py           # refresh backtest_metrics.csv (ensemble weights)
python scripts/run_scenario.py --scenario severely_adverse   # Fed CCAR path

scripts/launchd/install.sh           # (re)install the weekday schedule; --remove to drop
launchctl kickstart gui/$(id -u)/com.macrobot.daily-refresh  # run the scheduled job now
```

Keys: `FRED_API_KEY` and `EDGAR_USER_AGENT` live in `.env`, which is git-ignored. Never commit them.
The repo has a git-secrets hook. Assignments that look like credentials (a variable
named like a token, or an API-key keyword given a string literal) trip it, even in tests
and docs. Rename the variable or pass the value positionally rather than using `--no-verify`.

## 3. Model inventory

Verification status: **reproduced** means the model matches a published number or a stylized fact on real data.
**synthetic** means the model recovers a known DGP, but there is no real-data reproduction yet. **published-series wrapper** means the model republishes an
official series with diagnostics, without re-estimating it. **experimental** means
the model cannot yet reproduce its source (see CLAUDE.md §3). **calculator** means arithmetic on stated
assumptions with no estimated parameters and no public number to reproduce; trust it only as far as its inputs.

| Family | model_id | Paper | Status / key result |
|---|---|---|---|
| Rates | `acm_term_structure`, `acm_gsw` | Adrian-Crump-Moench 2013 | reproduced: 10y TP corr 0.91 vs NY Fed; on the GSW zero curve from 1971 the bias is about 11 bp |
| Rates | `diebold_li_dns` | Diebold-Li 2006 | reproduced: fit RMSE 5 bp, corr 0.9996 with ACM |
| Rates | `ang_piazzesi_macro_finance` | Ang-Piazzesi 2003 | reproduced: on 1962-2026 FRED data, fit 5.3bp and macro factors carry 39% of the 10y's variance (latent factors orthogonal to macro, annual growth, as in the paper). Its term premium correlates only 0.37 with ACM's, so it is out of the term-premium ensemble |
| Rates | `market_forwards` | Fama-Bliss 1987 | forwards over-predict the 10y; random walk is hard to beat |
| Rates | `policy_path` | GSS 2007 | bias-corrected market path beats no-change |
| Rates | `tips_breakeven_decomposition` | AACM 2016 | reproduced: 65% of the June-Dec 2008 fall in the 10y breakeven (−2.4pp) was TIPS liquidity, not expected inflation (−0.7pp) or the Cleveland IRP (−0.1pp). Output relabelled: breakeven − expected inflation is risk premium *plus* liquidity |
| Rates | `wu_xia_shadow_rate` | Wu-Xia 2016 | published-series wrapper: Atlanta Fed workbook (1990-2022-02) spliced with FEDFUNDS after liftoff; tests check the published trough (−2.99%, May 2014). Until 2026-12-18 it silently returned FEDFUNDS for the whole history |
| Credit | `excess_bond_premium` | Gilchrist-Zakrajšek 2012 | reproduced: 12m recession probit AUC 0.876 (paper about 0.89) |
| Credit | `credit_spread` | CDGM 2001 | distribution forecast: median about flat, fan calibrated; spread levels are not forecastable beyond no-change |
| Credit | `default_cycle_direct` | Duffie-Saita-Wang 2007 (direct multi-step) | **headline default view.** 4q RMSE 0.85x persistence on 115 origins 1997-2025, below 1 in every subperiod (`scripts/validate_default_direct.py`) |
| Credit | `default_cycle`, `_soft`, `_filings` | Duffie-Saita-Wang 2007 | ensemble members. Iterated hazard: 0.89x overall but 1.40x after 2016; `_soft` wins outside COVID |
| Credit | `consumer_credit_cycle` | Gross-Souleles 2002 | beats persistence |
| Credit | `stress_satellites` | Hirtle et al. 2016 | ex-pandemic stress elasticities that feed the Stress Lab |
| ABF | `abf_collateral` | Hirtle et al. 2016 | 8 loss equations + 6 collateral drivers. Student loans have R² 0, so they are held at baseline |
| ABF | `consumer_segments`, `consumer_metros` | Hirtle et al. 2016 | 256 segment equations (age, score, income, 51 states) and 386 metros |
| Macro | `consumer_spending` | Ganong-Noel 2019 (aggregate analogue) | reproduced: discretionary real spending −2.1% per +1 pp unemployment (t −5.4) vs −0.4% essentials; 2008-09 discretionary −9.8%, essentials +0.6%. Real wages matter for discretionary (+0.7 per 1%) |
| ABF | `consumer_delinquency` | Andersson et al. 2013 | reproduced: 2006-09 pecking order (mortgage/HELOC 90+ flows first above 1.25× 2005 in 2006Q3-Q4 and peak 6-12×; cards 2008Q3, 1.75×). Unemployment betas by product; real-wage term not significant |
| ABF | `consumer_early_warning` | Armantier et al. 2017 | 7 of 11 indicators lead card charge-offs by 4-5 quarters. Small sample: about 40 quarters with one upswing |
| Credit | `beige_book_credit` | Balke-Petersen 2002 | the 4-quarter change leads charge-offs; the level is coincident |
| Macro | `fed_speeches` | Apel & Blix Grimaldi 2012 | experimental, display only. 1,358 Board speeches 2006+ (564 policy speeches scored). Stance moves with the 2-year yield between meetings (+0.23) but leads neither the next statement (−0.05) nor the funds rate (out of sample 2-4% worse). Chair role read from the speech index (Warsh from 2026-08) |
| Macro | `fomc_stance` | Apel & Blix Grimaldi 2012 | experimental, display only. Dictionary hawk/dove score of 203 statements, 214 minutes (by release date), 96 press conferences (Chair only), 2002+. Statement-day 2-year yield move vs stance change corr +0.13 (−0.18 in 2011-19, +0.33 since 2020); adds nothing to a funds-rate forecast that uses bill and note yields. Live Haiku stance reads since 2026-11-25 |
| Macro | `beige_book_topics` | Balke-Petersen 2002; Filippou et al. 2024 (Cleveland Fed) | experimental, display only. FinBERT tone by District × topic, 2001+: overall tone vs GDP growth +0.56, housing tone leads starts +0.36, credit-quality tone leads card charge-offs −0.21. Labor tone helps `unemployment_direct` 2006-21 but hurts since 2022, so it is not used. Live Haiku reads since 2026-11-25 |
| Credit | `filings_distress` | Mayew et al. 2015 | reproduced (aggregate analogue): going-concern Δ4q leads C&I charge-offs, corr +0.50 on the cached 2001-2026 EDGAR fixture; forbearance recession AUC 0.74 |
| Credit | `cre_cycle` | Duca-Ling 2020 | reproduced: CRE lending standards lead prices (corr −0.63 at 2q) and delinquency (+0.70). Bank CRE delinquency forecast 0.83/0.87/0.91/0.93× persistence at 1-4q (`scripts/validate_cre.py`; 4q edge not significant) |
| Credit | `corporate_coverage` | Ippolito-Ozdagli-Perez-Orive 2018 | reproduced: floating-rate channel in the Census QFR, 1-year pass-through β ≈ 0.35-0.54 for bank-dependent classes under $1B vs 0.21 for $5B+. Coverage, leverage, rate paid by asset size (manufacturing, 2000-2026) |
| Credit | `floating_rate_credit` | IMF 2024 | **calculator**: arithmetic from rate path + assumed leverage distribution; no public number to reproduce (IMF uses proprietary data). Pensford curve used only if at most 7 days old |
| Credit | `volatility` | Bollerslev 1986 | rates-vol GARCH beats naive |
| Credit | `funding_stress` | Brunnermeier-Pedersen 2009 | loses to random walk out of sample |
| Labor | `unemployment_direct` | Shimer 2012 (flows); direct forecast | reproduced: flow steady state corr 0.997 with unemployment (ex 2020-21); ins/outs 49%/46%. Forecast 0.93-0.95× no-change at 1-24 months, 2000-2025 ex pandemic, below 1 in every subperiod (`scripts/validate_unemployment.py`) |
| Recession | `sahm_rule`, `yield_curve_recession_probit`, `nfci`, `recession_ensemble`, `gdp_at_risk` | Sahm 2019, Estrella-Mishkin 1998, Brave-Butters 2011, Berge-Jordà 2011, ABG 2019 | ensemble of probabilities, with disagreement surfaced |
| Nowcast | `mixed_frequency_dfm`, `stock_watson_dfm` | Bańbura-Modugno 2014, Stock-Watson 2002 | reproduced: BM2014 trace R² 0.939 |
| Macro | `bvar_minnesota` | Litterman 1986 | prior fixed 2026-12-15 (see §4). At or below the historical mean at 1-8 quarters |
| Macro | `component_inflation` | Atkeson-Ohanian 2001 | beats Atkeson-Ohanian |
| DSGE | `smets_wouters_2007` | Smets-Wouters 2007 | reproduced: monetary IRFs match Fig 4; 1966-2004 loglik −947 at posterior means (paper's marginal density ≈ −923). Calibrated, not re-estimated live. Historical shock decomposition |

## 4. Recent changes (2026-12-15 to 2026-12-20)

- **Credit-cycle views reconciled** (2026-12-20). TCRED's Global-tab "phase" was the BIS gap
  quadrant only; macrobot's `global_credit_cycle` phase (stress-aware) is now the cycle phase in
  both, and TCRED's quadrant is relabelled as the credit-gap clock. Build-up agrees in 17 of 18
  overlapping economies; the differences were realised stress and labels.
  `docs/cycle_views_reconciliation.md`.
- **Cycle triggers** (2026-12-20). `synthesis/cycle_triggers.py` + `scripts/run_cycle_triggers.py`
  (daily): for 47 economies, the gap to each phase change in the `global_credit_cycle` rule, the
  single-indicator move (native units) that would trigger it, historical odds, the transition
  matrix, indicator paths before past downturns and five pre-downturn markers. Generated
  `docs/cycle_triggers.md`; TCRED Global tab → Credit Cycle Watch. Reads the international
  models, changes none of them.
- **Text pipeline runbook + handoff tools** (2026-12-20). `docs/TEXT_PIPELINE.md` documents the
  whole text stack for the work-machine move; `scripts/text_pipeline_check.py` (setup check),
  `scripts/text_pipeline_bundle.py export|import` (caches + FinBERT in one file),
  `MACROBOT_FINBERT_PATH` (offline model) and `MACROBOT_LLM=off` (no external API).
- **Earnings releases** (2026-12-20). `data/edgar_earnings.py` (8-K Item 2.02 Exhibit 99, ~90
  companies in 7 credit-relevant groups, 2004+) and `earnings_tone` (FinBERT by topic, guidance
  raised/cut, credit phrases; group × quarter cells in the transcript-feed layout). 7,544
  releases; nothing passes out of sample. BDC credit tone vs the Baa spread (corr −0.48) is the
  strongest text signal so far but fails the 2018+ subperiod; credit tone peaks at the bottom of
  the loss cycle (wrong sign as a lead).
- **Fed speeches** (2026-12-20). `data/fed_speeches.py` reads the Board's yearly speech indexes
  (speaker, date, title, Chair role from the speaker line); `fed_speeches` scores policy speeches
  with the FOMC word list and builds a 45-day stance, speaker disagreement and the Chair's latest.
  Coincident with Board messaging, not a forecast input (`scripts/validate_fed_speeches.py`).
  Reserve Bank presidents are not covered (their own sites). TCRED: Fed Commentary tab.
- **FOMC stance** (2026-12-20). `data/fomc.py` reads statements, minutes (with their release
  dates) and press-conference transcripts (Chair's words only) from the Fed's calendars;
  `text/stance.py` scores sentences hawkish/dovish with a fixed word list (the published FOMC
  RoBERTa classifier is gated and non-commercial, so it was not used); `fomc_stance` builds
  point-in-time series and Haiku reads new documents (`FomcLlmReader`). Validation
  (`scripts/validate_fomc_stance.py`): weak event-study link, no out-of-sample gain over bill and
  note yields, so nothing feeds `policy_path`. TCRED: top of the Fed Commentary tab.
- **Text → numbers: Beige Book topics** (2026-12-20). New `macrobot.text` package shared by every
  unstructured source (and to be copied by the work-side transcript job): PDF word repair, sentence
  splitting, topic rules, FinBERT (`ProsusAI/finbert`, revision pinned) with a chunked on-disk score
  cache, and live Claude Haiku reads (`text/llm.py`). `beige_book_topics` splits all 207 reports into
  the National Summary and 12 Districts, scores 162,851 sentences, and exports tone, breadth and
  price/wage direction per topic. Rule: model inputs use FinBERT only (no hindsight); Haiku reads only
  releases from `LIVE_START` (2026-11-25) forward and stays display-only until about 8 quarters of live
  record beat FinBERT. Validation in `scripts/validate_beige_book_topics.py` (results in the model
  docstring). TCRED: Forecasts → Fed Commentary tab. Needs the `[text]` extra (torch, transformers,
  anthropic) and `ANTHROPIC_API_KEY` in `.env` for the Haiku layer; without the key the model still
  runs on FinBERT. Work transcript feed plan: https://claude.ai/artifact/BYdrep1HwyxGPtLKVD8H3A.

- **Stress Lab sliders reach the linked models** (2026-12-18). `scenario_link.linked_response` is now the
  single implementation of the linked arithmetic; `link_scenario` (scenario library) and the stress
  kit's reference engine both call it, and the kit ships `linked` (baselines + sensitivities),
  `expected_linked` checks and two new sliders (`cre_price_pct`, `real_wage_pct`; CRE prices also feed
  the ABF CRE-price driver). Presets now carry the scenarios' price / wage overlays. A test asserts that
  every preset's slider result equals its Scenario Chain row. TCRED's TypeScript engine mirrors it.
  - Student loans are now held at baseline in every stress (scenario library, sliders, the model's own
    stress table): their equation explains nothing (R² 0.00; federal reporting paused 2020-25), and its
    small negative unemployment coefficient had read as delinquency *falling* in a recession.
    `consumer_delinquency` marks equations with R² < 0.05 unusable, as `abf_collateral` does.
- **Rates models checked against published benchmarks** (2026-12-18). No rates model is `synthetic` now.
  - `wu_xia_shadow_rate` was broken: the series left FRED and the fallback returned FEDFUNDS as the
    "shadow rate" for all history (its reproduction compared FEDFUNDS with itself). New `data/wu_xia.py`
    reads the Atlanta Fed workbook (1990-2022-02); after liftoff the shadow rate equals the policy rate, so
    FEDFUNDS is spliced on. Status: a wrapper of the published series, not a re-estimation.
  - `tips_breakeven_decomposition`: breakeven − Cleveland expected inflation is not an inflation risk
    premium; against the Cleveland Fed's own IRP (no TIPS) it correlates −0.01. It is mostly the TIPS
    liquidity premium. Outputs renamed (`premium_plus_liquidity_*`) and `irp_cleveland_120m`,
    `tips_liquidity_120m` added. Reproduces AACM: 65% of the late-2008 breakeven fall was liquidity.
    Latest: 10y breakeven 2.13% vs expected inflation 2.70%; liquidity about −1.0pp.
  - `ang_piazzesi_macro_finance`: the macro factors explained 0.00 of the 10y because the latent factors
    were raw-yield PCs. Now orthogonal to the macro block with annual growth rates, as in the paper: macro
    share 0.39, fit 5.3bp. Its term premium then diverges from ACM's (corr 0.37), so `tp_10y` /
    `erate_10y` use ACM-GSW only (10y TP ensemble 0.74% → 0.63%).
- **Scenarios linked across models** (2026-12-18). New `synthesis/scenario_link.py`: each library
  `MacroScenario` now runs through every model from stored outputs, on one set of drivers (Δunemployment
  and Δpolicy from `transmit`, Δreal wage = −0.5 × the core-inflation surprise (assumption), Δhome /
  used-car / CRE prices from the `abf_collateral` drivers plus overlays). It reaches the unemployment
  path (baseline 12m + Δu), consumer delinquency by product, discretionary/essential spending, CRE
  delinquency (4q forecast shifted by the satellite) and interest coverage by firm size (ICR re-priced
  by each class's pass-through and the EBITDA shock), alongside the existing rates / spreads / losses.
  Baseline reproduces every model's baseline. Recession (Δu +2.05pp after Fed cuts): unemployment 6.0%,
  card 90+ flow 6.9→8.0%, mortgage 1.6→3.3%, discretionary spending −4.2%, CRE delinquency 2.1%,
  middle-market coverage 4.65→4.37x. `MacroScenario` gained `real_wage_pct`, `hpi_pct`, `car_pct`,
  `cre_price_pct` overlays; the models store the extra coefficients linking needs. TCRED scenarios carry
  `linked`. Not linked: Smets-Wouters (needs its own inversion; see `scenarios.ccar`) and the
  interactive Stress Lab sliders (TypeScript engine), which still cover the older chain only.
- **Commercial real estate** (2026-12-18). `cre_cycle` tracks bank CRE delinquency (all, top-100,
  other banks), charge-offs, the Fed CRE price index, SLOOS CRE tightening (spliced 1990-2026) and
  CRE loan growth. Forecasts delinquency 1-4 quarters ahead (logit direct regressions on price
  change + SLOOS, shrunk halfway; logit-scale bands): 0.83/0.87/0.91/0.93× persistence 2000-2024,
  below 1 in every subperiod; nothing beat persistence at 8 quarters, so it stops at 4. Stress uses a
  same-quarter satellite (R² 0.63) because the forecast equation's price term is positive (booms
  precede busts ~2 years on). Latest (2026Q3): delinquency 1.48% (large banks 1.60%, others 1.31%),
  forecast 1.29% in 4 quarters (band 0.9-2.1%); prices +2.7% y/y, 5.7% below peak; SLOOS −6.9 (net
  easing); stress (prices −20%, SLOOS +40) 2.4%. New ensemble concept `cre_delinquency`, live scoring,
  views evidence, TCRED views key `cre`. Limits: bank books only; no office split or CMBS in free data.
- **Interest coverage by firm size** (2026-12-18). New `data/census_qfr.py` reads the Census QFR
  historical database (keyless zip, 2000-2026, manufacturing by 11 asset-size classes).
  `corporate_coverage` computes EBITDA / interest, debt / EBITDA, the rate paid and the bank-loan
  share per class and for a middle-market aggregate ($50M-1B), plus each class's 1-year pass-through
  of T-bill moves. 2026Q3: middle-market coverage 4.65x (rate paid 7.3%, 59% bank debt), the
  $250M-1B class thinnest at 3.8x, $5B+ firms 6.95x (4.9%, 12% bank debt). Under +2pp and EBITDA
  −15%, middle-market coverage falls to 3.5x. Reproduces the floating-rate channel (Ippolito et al.
  2018): β ≈ 0.35-0.54 under $1B vs 0.21 for $5B+; 2021Q4-2024Q4 rates paid rose 2.2-3.6pp for most
  smaller classes vs 1.3pp for the largest. TCRED views key `corporate_coverage`. Limits:
  manufacturing only; class ratios are aggregates, so the weak tail within a class is not visible.
- **Unemployment forecast** (2026-12-18). `unemployment_direct` forecasts the unemployment rate
  1-24 months ahead from the 3-month change in initial claims and the 10y-3m slope (direct
  regressions, 1968+, regressors clipped at ±2 sd, change shrunk halfway to no-change; bands
  from the 5th/95th percentile errors, so the upside is wider). Out of sample 2000-2025 with
  pandemic-hit origins and targets excluded: 0.95 / 0.93 / 0.94 / 0.95 / 0.95 / 0.93× no-change at
  1 / 3 / 6 / 12 / 18 / 24 months (DM t −2.2 to −3.5), below 1 in every subperiod; gains are
  largest at turning points. Chosen from ~25 disclosed specifications; the CPS-flow gap and
  financial spreads did not add to claims + slope. Latest (Nov 2026): 4.0% now, 4.0% in 12 months
  (band 2.9-5.7%), 4.1% in 24. Flow diagnostics: steady state 3.98%, job-finding 24.6%/month,
  separation 0.85%/month. Joins the `unemployment` ensemble concept, live scoring (monthly
  anchor on the last published month) and the views evidence. October 2025 has no UNRATE
  (shutdown); estimation skips it.
  - Fixed: the Sahm rule had been frozen at September 2025 (4.4%, gap 0.23) because the missing
    October 2025 reading blanked its 3-month average and 12-month minimum for a year. An isolated
    missing month is now interpolated; it reads 4.0%, gap 0.0, and its recession-probability input
    falls to zero.
- **Discretionary vs essential spending** (2026-12-18). `consumer_spending` groups BEA real
  consumption in 15 categories (monthly 1959+, complete quarters) into discretionary, essential
  and mixed (Törnqvist aggregates), and regresses 4q growth on unemployment and real wages (1966+,
  2020-21 excluded). Per +1 pp unemployment: discretionary −2.1% (t −5.4; vehicles −3.3%,
  furnishings −3.0%, restaurants and travel −1.2%), essentials −0.4%. A 1% real-wage fall cuts
  discretionary 0.7% (t 4.0): unlike delinquency, spending does register the squeeze. In 2022-23
  real wages fell yet discretionary still grew 3.4% (strong jobs, pandemic savings). Essentials are
  54% of nominal spending, flat over the year. New `data/bea.py` reads BEA's bulk NIPA files (no
  key). TCRED views key `consumer_spending` (not yet displayed).
- **Consumer delinquency by product** (2026-12-18). `consumer_delinquency` regresses NY Fed flows
  into 30+ and 90+ day delinquency, by loan type, on unemployment, real wages and collateral
  prices (4q changes, 2003-2026, 2020-21 forbearance excluded, Newey-West t). The NY Fed parser
  now also reads the 30+ flows (`HHDC_NEW30_<TYPE>`).
  - Per +1 pp unemployment, the 90+ flow rises 0.87 pp for mortgages (t 4.2, 38% of its mean),
    0.44 for HELOCs, 0.54 for cards (t 4.4, 9%), 0.46 for other consumer loans, ~0 for auto
    (used-car prices matter instead, t −1.8) and student loans.
  - Ordering in 2006-09 reproduces Andersson et al. (2013): mortgages and HELOCs first and worst,
    auto next, cards last.
  - Caveats: the mortgage beta carries the 2008 house-price collapse (one housing bust in sample);
    the real-wage squeeze is not significant for any product. Separating those needs bureau data:
    the plan is the Claude Doc "Bureau-file plan: consumer payment hierarchy and macro
    sensitivities" (https://claude.ai/artifact/SpavCiBfqxoATcLa3xyp4h), and
    `load_bureau_sensitivities()` already reads its `bureau_sensitivities.csv` hand-off format from
    `data/desk/private/`.
  - Outputs: artifacts `consumer_delinquency_{sensitivities,stress,ordering}.csv`, TCRED views key
    `consumer_delinquency` (not yet displayed).
- **Experimental models resolved** (2026-12-18). No model is `experimental` any more.
  - `filings_distress`: kept going concern and forbearance; **retired** the restructuring-support
    and Chapter 11 shares and the composite (no signal: AUC 0.38/0.38/0.53). Reproduced the
    stylized fact that going-concern language leads credit losses: Δ4q z vs next-4q Δ C&I
    charge-offs corr +0.50 (tolerance ±0.15), forbearance recession AUC 0.74, both tested offline
    on a cached EDGAR/FRED fixture (`tests/fixtures/edgar_distress_shares_2001_2026.csv`). Views
    evidence `fd_composite_z*` replaced by `fd_going_concern_z_chg4q` and `fd_forbearance_z`; the
    TCRED filings panel drops the retired lines.
  - `floating_rate_credit`: reclassified as a **calculator**. It is arithmetic on a rate path and
    an assumed leverage distribution; the IMF numbers it cites rest on proprietary data, so there
    is nothing public to reproduce. Its value depends on replacing the stylized leverage inputs
    with the desk's book.
- **Smets-Wouters: risk-premium bug fixed, historical shock decomposition added** (2026-12-18).
  - Bug: `b` entered the consumption Euler rows in rate units (`+d7·b`, a 2026-05-29 edit)
    but the value-of-capital rows in consumption units (`1/d7`), so a fall in the risk premium
    cut consumption while raising investment. Restored SW2007's own scaling (coefficient 1 in
    the Euler). Log-likelihood at the posterior means on 1966-2004 went from −10,086 to −947
    (SW2007's log marginal density is about −923); smoothed shocks now run at 0.94-1.37σ
    (σ_b was 10.6×). SW forecasts move: next-quarter GDP growth 1.57 → 1.53 %/q, 4q-out
    inflation 0.28 → 0.18 %/q. The 2026-05-29 posterior run was made under the bad scaling.
  - `historical_decomposition()` splits each observable into steady state, initial condition and
    the 7 shocks, from the Durbin-Koopman disturbance smoother (`estimation.disturbance_smoother`).
    The parts add up exactly (tested to 1e-8). It matches SW2007's history: 2008Q4 GDP from
    risk-premium, investment and spending shocks; 1974 inflation from markups; 1980-81 rates
    from monetary shocks; wage markups carry 61% of 1966-2004 inflation variance.
  - Latest quarter (2026Q3): GDP growth 0.91 %/q = 0.43 trend + productivity 0.42 +
    investment 0.32 + lower risk premium 0.18 − spending 0.37 − price markup 0.14; inflation
    0.46 %/q, with price markups +0.60 offset by wage markups −0.45.
  - `scripts/sw_decomposition.py` writes `data/forecasts/sw_shock_decomposition.csv`; the daily
    refresh runs it, and the TCRED views payload carries the last 12 quarters as the additive key
    `shock_decomposition` (not yet displayed in TCRED).
- **Live forecast scoring** (2026-12-18). `forecasts/scoring.py` scores the forecasts the
  refresh *stored* against outcomes published since, with no refit. Each scored (concept,
  model) has a `Target` that places step 0: the run month (market models), the run quarter,
  or the last quarter published on the run date (from ALFRED). The benchmark is no-change
  as known on the run date. `scripts/score_live.py` writes `data/forecasts/live_scores.csv`
  and `live_scores_summary.csv`; the daily refresh runs it before synthesis, and the TCRED
  views payload carries it as the additive key `live_skill`.
  - First read (2026-12-18): 162 forecasts, but only three run dates (2026-06-10, 06-15,
    11-17), so this is anecdote, not evidence. Pooled RMSE vs no-change: the DFM nowcasters
    0.54-0.57 on GDP and 0.44 on CPI; ACM and market forwards 0.70-0.98 on yields while
    Diebold-Li and Ang-Piazzesi are about 1.0-1.1; IG/HY OAS 0.68/0.77 (one run date);
    the older default models 2.4-3.3 on 1-2 quarters (`default_cycle_direct` has no
    scored forecasts yet: it was first stored 2026-12-18).
  - Not scored: term premium, recession probabilities, Smets-Wouters observables, horizon-0
    only models and volatility (reasons in the module docstring). TCRED does not display
    `live_skill` yet.
- **Real-time (as-known-at) backtests and FRED-MD/QD vintages** (2026-12-18).
  - `backtest_default_cycle` and `backtest_core_pce` take `vintage=True`: every input is
    the ALFRED snapshot as of the origin, and the forecast is read at whatever step lands on
    origin + 4 quarters (the last known quarter usually lags the origin by one).
    `scripts/backtest.py` now runs them in vintage mode by default.
    Results over 24 origins (RMSE, model / benchmark):

    | Backtest | Revised data | Real time |
    |---|---|---|
    | `default_cycle_direct` vs persistence | 0.140 / 0.175 (0.80) | 0.164 / 0.210 (0.78) |
    | `component_inflation` vs Atkeson-Ohanian | 1.25 / 1.55 (0.81) | 1.46 / 1.75 (0.83) |

    ALFRED has no IA001260M snapshots before 2023-09, so core PCE uses final data for that
    one series at earlier origins and the row is labelled `vintage_partial`.
  - Fixed: `backtest_default_cycle`, `backtest_consumer_credit` and `backtest_core_pce` were
    labelled `vintage` although they ran on revised data; their pseudo rows now say `pseudo`.
  - Fixed: `component_inflation` read a partly observed final quarter (1-2 months) as a full
    quarter. Price series now drop it. Live 4q core PCE moves from 2.57% to 2.55%.
  - `data/fredmd.py` now works: `FredMdSource` reads FRED-MD/QD vintage files
    (`data/cache/fredmd/{monthly,quarterly}/YYYY-MM.csv`), applies the published tcodes and
    the McCracken-Ng outlier rule, and picks the file known at a date (a vintage for month M
    counts from the last day of M). `DynamicFactorModel.from_fredqd(vintage=…)` fits the
    Stock-Watson DFM on the full FRED-QD panel.
  - The St. Louis Fed site stalls scripted downloads from this Mac, so
    `scripts/fetch_fredmd.py` fails here. Save the files from a browser (see
    `docs/DATA_SOURCES.md`). No vintages are on disk yet, so `from_fredqd` has not
    been run on real data.
- **Desk inputs can now be supplied as files** (2026-12-17). Put `abf_spreads.csv` (marks) and
  `abf_deals.csv` (the user's own deals, one row per tranche) in `data/desk/private/`, which is
  git-ignored. Private marks override generic rows for the same structure and rating, and
  desk deals are added alongside the 11 generic structures. A malformed file warns and falls back
  to generic, so the refresh never breaks; `python scripts/check_desk_inputs.py` lists the
  problems. The template is `data/desk/abf_deals.example.csv` and the loader is `synthesis/desk_inputs.py`.

- **New headline default model, `default_cycle_direct`** (2026-12-17). It is a
  direct h-quarter regression of the change in the logit C&I charge-off rate on
  three inputs: the rate's own 4q momentum, the 4q change in unemployment, and SLOOS
  tightening. Drivers are winsorized at ±2 sd, and the predicted change is shrunk
  halfway toward no-change. The specification came from a disclosed search of about
  30 variants. On 115 expanding-window origins (1997-2025), 4q RMSE relative to
  persistence is 0.85 overall (DM t −2.3): 0.79 for 1997-2007, 0.87 for 2008-2015
  and 0.96 for 2016+. It is below 1 in every subperiod at 1-6q, but at 8q it is 1.14
  after 2016. On the 24 recent origins used for ensemble weights, its RMSE is 0.140,
  against 0.175 for persistence and 0.24-0.49 for the other default models. It now
  feeds the `default_rate_*` headline evidence and carries 44% of the ensemble weight.
- The earlier "nothing beats persistence" verdict came from a 16-24 origin window
  dominated by COVID. On the long window the iterated hazard also wins overall (0.89),
  but its pull toward the full-sample mean costs it after 2016 (1.40). Holding
  momentum and SLOOS fixed, the unemployment loading is negative (about −0.4) and
  stable across samples ending 2005-2026: unemployment that has already risen marks
  a late cycle.

- **Forecasts had been stale** since 2026-11-18 because nothing was scheduled. A weekday LaunchAgent now runs the refresh (§1).
- **Tests were overwriting the live TCRED export.** `tests/test_update.py` called
  `update_forecasts` without an export path, so every `pytest` run replaced
  `data/forecasts/tcred_export.parquet` with one fake row. An autouse fixture in
  `tests/conftest.py` now points `SETTINGS.forecast_dir` at a temp directory.
- **BVAR prior bug.** The dummy-observation Minnesota prior ignored μ
  (`cross_tightness`) and the σ_i/σ_j scaling, and it shrank differenced series toward a
  random walk (δ = 1). The model now uses equation-by-equation Theil mixed estimation with δ = 0.
  On 99 expanding-window origins (2000-2024), geometric-mean RMSE relative to the historical mean
  improved from 1.21 to 1.04 at h = 1, from 1.15 to 1.00 at h = 4, and from 1.12 to 1.00 at h = 8.
  New tests check that μ affects the fit and that the fit does not depend on units. The synthetic test
  VAR was also explosive (lag sums of 1.125); it is now stable.
- Lint and types are clean: ruff went from 219 errors to 0 and mypy from 178 to 0. Generated notebooks are
  excluded from ruff. `ruff format` is deliberately **not** applied, because it would rewrite 165
  files and destroy the hand-aligned comment columns.
- The pandas fragmentation warnings that flooded run logs are gone: `abf_collateral` and
  `consumer_segments` now build their frames once. Coefficients are verified identical.

## 5. Known weaknesses

- **Defaults:** `default_cycle_direct` beats persistence, but the margin after 2016 is thin
  (0.96 at 4q), and at 8q it loses (1.14). The target is a bank C&I charge-off
  proxy, not a speculative-grade default rate.
- **ABF coverage:** aircraft, data centers, royalties and CLO tranches are named in the UI
  but not modelled. Student loans have no usable equation.
- **Placeholders:** until the desk files arrive in `data/desk/private/`, the playbook runs on
  generic spreads (`source=generic`) and 11 illustrative deals. Every loss multiple there is an assumption.
- **Data stubs:** `data/bls.py` raises `NotImplementedError` (`data/bea.py` reads BEA's bulk NIPA files). The GDP,
  inflation, unemployment, default-rate and core PCE backtests use ALFRED vintages; consumer
  credit, policy path and the market-data backtests use final data (market data is not revised).
- **FRED-MD files** must be downloaded by hand (see §4).
- **Environment:** this FRED endpoint caps ICE BofA OAS series at about 3 years, so daily-OAS
  backtests are not possible here; use BAA10Y-type series.
- **Pensford:** the forward curve is read from ccflows-ui's saved file. It is used only if
  it is no more than 7 days old; otherwise the Treasury-forward fallback is used.
- **Store growth:** every run appends about 12k rows to `forecasts.parquet`. Load time will
  grow with daily runs; consider partitioning by year or compacting old runs.
- **BVAR bands** use the one-step residual σ at every horizon (stated in its docstring).
- **TCRED schema** has never been formally confirmed with the user (CLAUDE.md §7).

## 6. Next steps (prioritized)

1. **Desk inputs:** the loader is built; waiting on the files from the user's work agent
   (`data/desk/private/abf_spreads.csv`, `abf_deals.csv`). Run `scripts/check_desk_inputs.py` when
   they arrive, then refresh.
2. **Proprietary-data plug-ins:** a Moody's/S&P HY default series would
   be the natural target for `default_cycle_direct`; rating migration, recovery/LGD, card-by-score, and an interface for
   the user's auto loan tapes. Those tapes are processed outside this repo; do not build ingestion for them here.
3. Live scoring follow-ups: a TCRED panel for `live_skill`; score volatility and the
   recession probabilities once 12 months have passed; use live scores in ensemble weights
   once each concept has enough run dates.
4. Smets-Wouters follow-ups: rerun `scripts/estimate_sw.py` now that `b` is scaled correctly;
   check why the live forecast expects 1.5 %/q GDP growth next quarter (trend 0.43, last 0.91),
   likely the demeaned-hours observable; a TCRED panel for `shock_decomposition`.
5. **Text sources, next:** EDGAR 8-K earnings press releases (Item 2.02,
   Exhibit 99). FOMC stance is built (dictionary fails the test); revisit with Haiku stance once
   about 8 quarters of live reads exist. Then test FinBERT credit-quality tone in place of the lexicon
   index in `default_cycle_soft`. Work transcript feed waits on compliance (plan doc in §4).
6. `floating_rate_credit`: take leverage median and dispersion from the desk's book (a desk-input
   file like `abf_deals.csv`) instead of the stylized defaults. `corporate_coverage` gives the
   public QFR middle-market aggregate (debt/EBITDA 3.3x, rate 7.3%) as a reference point.

## 7. Environment notes

- Runs on the user's Mac (Python 3.14 venv in `.venv`). Network, scipy, pytest, ruff and mypy are all available.
- The DSGE solver auto-selects scipy gensys (QZ) and falls back to the numpy iterator in `solvers/linre.py`.
- Raw pulls are cached under `data/cache/` with per-source TTLs (FRED 12 h). Before 2026-11-17 the
  cache had no expiry.
- TCRED is downstream only: macrobot never imports it. Stage explicit paths when
  committing in `../situation-monitor`, because other sessions work there concurrently.

## 8. Repo map

```
CLAUDE.md               how we work (read first)
docs/STATUS.md          this file          docs/HISTORY.md   iteration log 1-62
docs/{ROADMAP,ARCHITECTURE,DATA_SOURCES}.md
knowledge/              reading list, consolidated learnings, papers/*.md
src/macrobot/
  text/        clean (PDF repair, sentences), topics, scoring (FinBERT + cache), beige_book
               (District split), stance (hawk/dove words), llm (live Haiku reads)
  data/        fred, treasury (GSW), nyfed_hhdc, nyfed_sce, phil_cce, beigebook, edgar_fts,
               pensford, fredmd (FRED-MD/QD vintages), bea (bulk NIPA files), fomc (statements,
               minutes, press conferences), fed_speeches (Board speeches); stub: bls
  models/      term_structure/ credit/ macro/ nowcasting/ dsge/   (see §3)
  solvers/     linre (numpy), gensys (scipy QZ)
  forecasts/   store (append-only parquet), registry, update, vintages, scoring (live)
  synthesis/   views, ensemble, transmission, stress_kit, abf_structures, abf_playbook
  scenarios/   CCAR coordinator, Fed CCAR ingest, library, report
  reporting/   tcred (bundle v0.3.0), validation
  service/     FastAPI app (scenarios + forecasts endpoints)
scripts/       daily_refresh.sh, launchd/, update_forecasts, run_synthesis, backtest,
               run_scenario, validate_*, _build_notebook_* (generate docs/notebooks)
tests/         offline; conftest isolates data/forecasts
```

## 9a. International credit cycles (new 2026-12-20)

Start with `docs/INTERNATIONAL_ARCHITECTURE.md` (handover guide), then `docs/INTERNATIONAL_SOURCES.md`
(per-source reference); `docs/INTERNATIONAL.md` is the plan and build log. `src/macrobot/data/intl/`
holds five sources (BIS, IMF FSI, OECD, ECB, Eurostat) in one tidy panel
(`scripts/update_intl.py` → `data/cache/intl/panel.parquet`, coverage in
`docs/international_coverage.md`); `models/credit/global_credit_cycle.py` (registered,
experimental) scores the corporate and household cycle of each country and calls a phase;
TCRED key `global_credit_cycle`. The TCRED frontend panel is not built yet.
**Ready to model** (2026-12-20): crisis dates (`data/intl/crises.py`: JST + ESRB), modeling
tables (`data/intl/modeling.py`, `scripts/update_intl.py --modeling`, data card
`docs/international_modeling_data.md`) and readiness checks with baselines
(`scripts/validate_intl.py` → `docs/international_validation.md`). Start from the
"Ready to model" section of `docs/INTERNATIONAL.md`. First model on it: panel local
projections (`models/credit/panel_local_projections.py`, `scripts/run_panel_lp.py` →
`docs/panel_local_projections.md`); second: global vs local factors
(`models/credit/global_local_factors.py`, `scripts/run_global_local.py` →
`docs/global_local_factors.md`); third: the JST crisis logit (`models/credit/crisis_logit.py`,
`scripts/run_crisis_logit.py` → `docs/crisis_logit.md`). All three run daily from
`scripts/daily_refresh.sh` (international block, before update_forecasts). All three are registered (forecast store: lp_*, glf_*, crisis_p_*).

## 9. Sibling repo: corp-credit

**corp-credit is moving to the user's work computer; macrobot stays here.** After the move the
read-only link below is gone: anything macrobot needs from it must be copied here (or rebuilt
from the public source) before then. That is why international data lives in macrobot.

`../corp-credit` is a separate project, built 2026-12 for the same user: a Parquet + DuckDB warehouse of
public corporate-credit data and a loan-level Monte Carlo loss engine for the desk's loan books. It overlaps
with the credit side here, so check it before building corporate-credit data or default models. Entry
points: its `README.md`, `docs/HANDOFF.md` (status and open items), `docs/design.md` (engine), `docs/sources.md`.

- **What it has.** BDC loan positions with marks, PIK and non-accrual flags (SEC BDC data sets), N-PORT and
  ETF / CLO fund holdings, EDGAR credit agreements and covenants, credit events (EDGAR 8-Ks, CourtListener,
  FJC bankruptcy filings), bank C&I quarterly data (FFIEC / FDIC), SBA 7(a) / 504 loan-level data, Census BDS,
  SNC, WARN, Fed Z.1, and the Fed DFAST supervisory scenarios (2022-2026) in `macro_series`.
- **Cycle factor** (`systematic_factor` view; `corpcredit nowcast`). A quarterly Vasicek systematic factor Z
  (negative = stress): `z_chargeoff_fred` inverts bank C&I charge-offs; `z_blend` adds SLOOS, spreads, NFCI,
  fund and SBA indicators; `z_private` inverts the BDCs' reported non-accrual share (since 2026-12-20; the earlier
  flag-based version read −1.1 in 2026Q3, but flag coverage rose from ~10 % to ~100 % of reported non-accruals in
  2025H2-2026 — a disclosure change, not stress); `z_mm` = mean(z_blend, z_private). 2026Q2: z_blend ≈ −0.2,
  z_private ≈ +0.1, z_mm ≈ −0.1 — no private-credit stress in the reported data.
- **Engine scenarios.** Its severe scenario is calibrated to the Fed DFAST severely adverse trough (Z = −2.79).
  Since 2026-12-20 (agreed with the user) macrobot exports Fed scenario macro paths
  (`scripts/export_scenarios_for_corpcredit.py` → `data/forecasts/scenario_paths_for_corpcredit.json`, daily);
  corp-credit maps them to Z paths (`corpcredit macro-scenarios`). File hand-off only.
- **Possible uses here (not built).** Corporate default targets that are closer to a speculative-grade
  default rate than the bank C&I charge-off proxy (see §5 *Defaults*): FJC Chapter 11 filings ≥ $10M
  liabilities (monthly, 2008-), the BDC hard / broad default rates (quarterly, 2023-, short), and EDGAR
  default events. Its `borrower_financials` (public-filer XBRL leverage and coverage) is a firm-level
  complement to `corporate_coverage`'s QFR aggregates.
- **Boundary.** Read its Parquet files or a read-only DuckDB connection; never import `corpcredit` and never
  write into its `data/`. Both repos export to TCRED independently: corp-credit through
  `situation-monitor/plugins/corpcredit.py` (`CC_*` series), macrobot through `reporting/tcred.py`. The same
  public series (for example FRED HY OAS, SLOOS) exist in both; neither is the master copy.
