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
| 6 | `models/credit/global_credit_cycle.py`: scores + phase per country-sector, with tests | todo |
| 7 | TCRED export (world-view payload) and docs | todo |
| 8 | National add-ons (BoE, UK Insolvency Service, RBA, StatCan, Japan) where the panel is thin | later |

Country codes: ISO 3166 alpha-2 everywhere (BIS / ECB / Eurostat native; IMF and OECD ISO3 are mapped in
`data/intl/countries.py`). Aggregates keep the source's code (BIS `XM` = euro area).
