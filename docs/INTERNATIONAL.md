# International credit cycles: data plan and build status

> Goal (user, 2026-12-20): give macrobot enough public data to estimate **where each major economy is in its
> corporate and its consumer credit cycle**. This file is the plan, the source inventory and the build log.
> Keep it current; STATUS.md links here.

## Why it lives in macrobot (not corp-credit)

corp-credit (`~/corp-credit`) is the US corporate loan-level warehouse and is moving to the user's work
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
| 8 | National add-ons (BoE, UK Insolvency Service, RBA, StatCan, Japan) where the panel is thin | later |

Country codes: ISO 3166 alpha-2 everywhere (BIS / ECB / Eurostat native; IMF and OECD ISO3 are mapped in
`data/intl/countries.py`). Aggregates keep the source's code (BIS `XM` = euro area).

## First reading (2026-12-20, full-history z-scores)

Most advanced economies read **recovery** on both cycles: credit-to-GDP below trend, debt service
below average, realised stress near normal. Exceptions worth watching:
* **US corporate — repair** (S +0.6): bankruptcies (OECD) and the bank NPL ratio (IMF) are up
  while leverage is low. Consistent with corp-credit's private-credit reading (BDC defaults,
  z_private −1.1 in 2026Q3).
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
The daily refresh runs the last two (the model refreshes stale source caches itself, 7-day TTL).
Outputs: `data/forecasts/global_credit_cycle_latest.csv` (every country × cycle with drivers),
`global_credit_cycle_history.csv` (all quarters), the `global_credit_cycle` key in
`tcred_views.json`, and `gcc_*` rows in the forecast store (non-thin rows only).

## Next

1. TCRED panel (situation-monitor) for the world view: table by country with corporate and
   household phase, B / S, drivers; a B-vs-S scatter.
2. National add-ons where corporate stress is missing or stale: UK Insolvency Service (GB
   bankruptcies stop 2025Q3 in OECD), Japan (TSR / TDB bankruptcies), Korea, and BoE card
   write-offs for UK households.
3. Splice the pre-2020 ECB NPL definition (I7000) so euro-area NPL z-scores use 2015- history.
4. Real-time (expanding-window) backtest of the phase calls against crisis dates (Laeven-Valencia
   systemic banking crises database; the ESRB crises database for Europe).
5. Add the papers to knowledge/ with exact quotes (Drehmann & Juselius 2014; Drehmann, Borio &
   Tsatsaronis 2012; Adrian, Boyarchenko & Giannone 2019) and replace the paraphrases.
