# Source reference (generated 2026-12-21 by `corpcredit source-reference`)

One card per registered source, generated from the code (class metadata, URL literals, module docstring) and the live warehouse (rows, raw archive, last runs). Do not edit by hand: change the source module's docstring or metadata instead. How the sources fit together: `docs/ARCHITECTURE.md`; narrative catalogue, dead ends and research: `docs/sources.md`; field-level detail per table: `docs/data_dictionary.md`.

Schedule: **daily** = run by the 02:30 job every day (`scripts/update.sh` DAILY list); **monthly** = only in the full run on the 5th of each month (or `scripts/update.sh all`). Keys live in `.env` (copy by hand; never commit).

## At a glance

| source | title | segment | tables | rows | schedule | key | last success | raw archive |
|---|---|---|---|---|---|---|---|---|
| [`dfast`](#dfast) | Fed supervisory stress tests: bank loss rates by portfolio (2013+), scenario paths, corporate modeled loss rates, hypothetical portfolios | bank_ci | reference_tables, macro_series | 7,433 | monthly | — | 2026-12-18 | 38 files, 2 MB |
| [`fdic`](#fdic) | FDIC BankFind: bank x quarter C&I loans, charge-offs, recoveries, past due, nonaccrual (1984+) | bank_ci | bank_quarter | 18,625,758 | monthly | — | 2026-11-20 | 170 files, 437 MB |
| [`fred`](#fred) | FRED: bank C&I charge-offs/delinquency, SLOOS, spreads, rates, cycle drivers | bank_ci | macro_series | 120,512 | daily | FRED_API_KEY | 2026-12-21 | 45 files, 2 MB |
| [`snc`](#snc) | Shared National Credit report: criticized and classified syndicated commitments 1989+ (Appendix B) | bank_ci | macro_series | 370 | monthly | — | 2026-12-18 | 3 files, 1 MB |
| [`etf_holdings`](#etf-holdings) | Daily ETF holdings (SRLN, FTSL loans by LoanX id; JAAA AAA CLO tranches by CUSIP), archived per day | bsl | loans, loan_observations | 4,165 | daily | — | 2026-12-21 | 10 files, 7 MB **irreplaceable** |
| [`nport`](#nport) | SEC N-PORT bulk: quarterly loan-level holdings of ~250 loan funds (marks, default/PIK/arrears flags, LoanX ids) | bsl | loans, loan_observations | 2,271,991 | monthly | — | 2026-11-20 | 29 files, 11,935 MB |
| [`edgar_covenants`](#edgar-covenants) | Credit agreement financial covenants from EDGAR EX-10 exhibits (leverage / coverage levels, step-downs, springing, cov-lite) | large_corporate | covenants | 9,871 | monthly | — | 2026-12-18 | 15,787 files, 1,060 MB |
| [`edgar_debt`](#edgar-debt) | EDGAR financial statement & notes data sets: facility-level debt facts (revolver capacity vs drawn, margins, maturities), 2009+ | large_corporate | loans, loan_observations | 1,455,624 | monthly | — | 2026-12-18 | 82 files, 106 MB |
| [`edgar_events`](#edgar-events) | EDGAR full-text search: 8-K bankruptcy / triggering-event / forbearance / event-of-default filings per filer (2010+) | large_corporate | credit_events | 6,159 | daily | — | 2026-12-21 | 816 files, 71 MB |
| [`edgar_fundamentals`](#edgar-fundamentals) | EDGAR XBRL frames: annual public-company fundamentals (debt, EBITDA proxy, interest, assets) 2009+ | large_corporate | borrower_financials | 129,176 | monthly | — | 2026-11-20 | 204 files, 212 MB |
| [`edgar_petition`](#edgar-petition) | Chapter 11 petition-date revolver balances from bankruptcy 8-Ks (Item 2.04) and first-day declarations | large_corporate | credit_events | 540 | monthly | — | 2026-12-18 | 2,433 files, 1,660 MB |
| [`edgar_plans`](#edgar-plans) | Chapter 11 disclosure statements on EDGAR: class-level estimated plan recoveries (LGD), 2001+ | large_corporate | credit_events, reference_tables | 5,356 | monthly | — | 2026-12-18 | 1,991 files, 1,619 MB |
| [`edgar_revolvers`](#edgar-revolvers) | EDGAR XBRL frames: public-company revolver capacity vs drawn by quarter (utilisation / CCF evidence, 2009+) | large_corporate | loans, loan_observations | 23,730 | monthly | — | 2026-11-20 | 349 files, 11 MB |
| [`exim`](#exim) | EXIM Bank authorizations: deal-level exposure, disbursement and outstanding (utilisation), FY2007+ | large_corporate | loans | 53,062 | monthly | — | 2026-11-20 | 2 files, 20 MB |
| [`bdc`](#bdc) | SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates) | middle_market | loans, loan_observations, macro_series | 1,176,079 | monthly | — | 2026-12-18 | 24 files, 506 MB |
| [`courtlistener_bk`](#courtlistener-bk) | CourtListener bulk dockets: business bankruptcy filings in all US bankruptcy courts (2010+), for private-borrower name matching | middle_market | credit_events | 183,767 | monthly | — | 2026-12-18 | 2 files, 8 MB |
| [`courtlistener_cases`](#courtlistener-cases) | Private bankruptcy case outcomes and RECAP plan / first-day documents via the CourtListener API (budgeted) | middle_market | credit_events | 118 | daily | COURTLISTENER_TOKEN | 2026-12-21 | 174 files, 7 MB **irreplaceable** |
| [`fjc_bankruptcy`](#fjc-bankruptcy) | FJC Integrated Database: business bankruptcy cases FY2008+ (chapter, size bands, small business, prepack, disposition) | middle_market | credit_events, macro_series | 235,244 | monthly | — | 2026-12-18 | 3 files, 918 MB |
| [`mslp`](#mslp) | Fed Main Street Lending Program: 1,835-loan 2020 tape + MS Facilities LLC charge-off anchors | middle_market | loans, reference_tables | 1,908 | monthly | — | 2026-12-18 | 1 files, 0 MB |
| [`warn`](#warn) | WARN Act layoff / closure notices, ~40 states (Big Local News consolidated file) | middle_market | credit_events, macro_series | 53,312 | daily | — | 2026-12-21 | 1 files, 8 MB |
| [`edgar_sic`](#edgar-sic) | EDGAR financial statement data sets: CIK -> SIC / state / FYE for XBRL filers | reference | entities | 13,545 | monthly | — | 2026-11-20 | 11 files, 871 MB |
| [`nrsro_ex1`](#nrsro-ex1) | Form NRSRO Exhibit 1: agency-official 1/3/10-year transition + default matrices (Moody's, S&P, Fitch) | reference | reference_tables | 25,273 | monthly | — | 2026-11-20 | 3 files, 2 MB |
| [`rating_history`](#rating-history) | Rule 17g-7 rating action histories (ROCR XBRL): Egan-Jones obligor and instrument ratings 2011+, one-year transition matrix | reference | ratings, reference_tables | 880,875 | monthly | — | 2026-12-18 | 1 files, 13 MB |
| [`refs`](#refs) | Published calibration anchors (S&P/Moody's/Basel/Fed/academic) keyed into reference_tables | reference | reference_tables | 155 | monthly | — | 2026-12-18 | 0 files, 0 MB |
| [`cdfi`](#cdfi) | CDFI Fund TLR: ~1M loan-level CDFI loans per year with rate, term, NAICS and loan_status (FY2015, FY2018+) | small_business | loans, credit_events | 1,973,489 | monthly | — | 2026-11-20 | 12 files, 379 MB |
| [`census_bds`](#census-bds) | Census Business Dynamics Statistics: employer-firm death rates by sector × size and sector × age, 1978+ (private-firm default proxy) | small_business | macro_series, reference_tables | 16,130 | monthly | — | 2026-12-18 | 3 files, 3 MB |
| [`ct_ucc`](#ct-ucc) | Connecticut lien filings: UCC financing statements (lender of record) and tax liens against businesses (active snapshot) | small_business | credit_events | 418,791 | monthly | — | 2026-12-18 | 1 files, 357 MB |
| [`sba`](#sba) | SBA 7(a) + 504 FOIA loan tapes (loan-level, charge-offs with amounts, 1991+) | small_business | loans, credit_events | 3,431,162 | monthly | — | 2026-11-20 | 8 files, 1,023 MB |
| [`ssbci`](#ssbci) | Treasury SSBCI 1.0 + 2.0 transaction datasets (small-business loans with loss fields) | small_business | loans, credit_events | 30,390 | monthly | — | 2026-11-20 | 2 files, 9 MB |

## dfast

**Fed supervisory stress tests: bank loss rates by portfolio (2013+), scenario paths, corporate modeled loss rates, hypothetical portfolios** (`dfast`, `src/corpcredit/sources/dfast.py`)

| field | value |
|---|---|
| status | active |
| segment | bank_ci |
| landing page | https://www.federalreserve.gov/supervisionreg/dfa-stress-tests.htm |
| tables written | reference_tables, macro_series |
| granularity | reference_table |
| publisher cadence | annual (scenarios Feb, results / methodology June) |
| history | 2013 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/dfast/` — 38 files, 2 MB |
| last run | 2026-12-18T19:15 — updated |
| last success | 2026-12-18T19:15 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| reference_tables | dfast | 1 | 5,353 | 0.1 |
| macro_series | dfast | 1 | 2,080 | 0.0 |

Endpoints and links in the code:

* <https://www.federalreserve.gov/supervisionreg/files/public_results_DFAST_>
* <https://www.federalreserve.gov/supervisionreg/dfa-stress-tests->
* <https://www.federalreserve.gov/publications/>
* <https://www.federalreserve.gov/supervisionreg/files/>
* <https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-{y}.htm>
* <https://www.federalreserve.gov/publications/{y}-{m}-supervisory-stress-test-methodology-modeled-loss-rates.htm>
* <https://www.federalreserve.gov/supervisionreg/dfa-stress-tests.htm>
* <https://www.federalreserve.gov>

How it works, quirks and caveats (module docstring):

```text
Federal Reserve supervisory stress tests (DFAST): bank loss rates, scenario paths, modeled loss rates, hypothetical corporate portfolios.

Replaces the hand-keyed DFAST rows in reference/parameters.json.
  results    https://www.federalreserve.gov/supervisionreg/files/public_results_DFAST_<Y>.csv — the latest file carries every exercise
             since DFAST 2013: bank × exercise × scenario projected 9-quarter loan loss rates by portfolio (C&I, CRE, first mortgage,
             card, other consumer, other, total) plus capital ratios.
  scenarios  linked from https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-<Y>.htm : `<Y>_Final_Supervisory_{Baseline,
             Adverse,Severely_Adverse}_Domestic.csv` (quarterly macro paths: GDP, unemployment, BBB yield, VIX, CRE / house prices …).
  modeled loss rates
             https://www.federalreserve.gov/publications/<Y>-june-supervisory-stress-test-methodology-modeled-loss-rates.htm : loan-level
             loss-rate distribution (25th / median / 75th, portfolio average) for corporate segments sector × secured × IG/NIG, and the
             loss rates of three hypothetical corporate portfolios published as loan-level CSVs (`corporate-{low,typical,high}-risk-<Y>.csv`,
             200 loans each: rating, facility type, lien, NAICS-2, committed / utilised exposure, rate, term). The portfolios let the
             engine be run on the Fed's own book and compared with the Fed's number (`corpcredit calibrate`).

Output (all `reference_tables` unless noted):
  stress_anchor        universe `dfast_bank_<portfolio>`, from_rating = scenario: aggregate loss rate (value), cross-bank p10 / median /
                       p90 / min / max and n banks in extra; period = exercise ("DFAST 2026"). Per-bank rows under universe `dfast_bank:<rssd>`.
  modeled_loss_rate    universe `y14_corporate`, from_rating = segment (e.g. nonfinancial_secured_nig): value = portfolio-level average,
                       p25 / median / p75 in extra; from_rating `portfolio_<risk>` for the hypothetical portfolios.
  macro_series         series_id `dfast<Y>_<scenario>:<variable>`, quarterly paths.
Loss rates are 9-quarter cumulative losses as a percentage of average loan balances (results) or of initial utilised exposure (modeled).
```

## fdic

**FDIC BankFind: bank x quarter C&I loans, charge-offs, recoveries, past due, nonaccrual (1984+)** (`fdic`, `src/corpcredit/sources/fdic.py`)

| field | value |
|---|---|
| status | active |
| segment | bank_ci |
| landing page | https://api.fdic.gov/banks/docs |
| tables written | bank_quarter |
| granularity | bank_quarter |
| publisher cadence | quarterly (~60 days after quarter end) |
| history | 1984Q1 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/fdic/` — 170 files, 437 MB |
| last run | 2026-11-20T15:00 — updated |
| last success | 2026-11-20T15:00 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| bank_quarter | fdic | 170 | 18,625,758 | 123.5 |

Endpoints and links in the code:

* <https://api.fdic.gov/banks/docs>
* <https://api.fdic.gov/banks/financials>

How it works, quirks and caveats (module docstring):

```text
FDIC BankFind `financials` API — bank × quarter C&I loan performance from 1984Q1.

https://api.fdic.gov/banks/docs . No key. Fields (all $000; flows are YEAR-TO-DATE in call reports):
LNCI C&I loans, DRCI charge-offs, CRCI recoveries, NTCI net charge-offs, P3CI 30-89 dpd, P9CI 90+ dpd,
NACI nonaccrual, plus ASSET, LNLSNET, NTLNLS, ELNATR (provisions) for context. One request per quarter
(paged by 10,000); quarters older than 15 months are treated as immutable. Lands in `bank_quarter` long
format; the derived view `bank_ci_quarterly` de-cumulates YTD flows and computes rates, and `ci_aggregate`
sums the industry so it can be checked against FRED CORBLACBS / DRBLACBS.
```

## fred

**FRED: bank C&I charge-offs/delinquency, SLOOS, spreads, rates, cycle drivers** (`fred`, `src/corpcredit/sources/fred.py`)

| field | value |
|---|---|
| status | active |
| segment | bank_ci |
| landing page | https://fred.stlouisfed.org/ |
| tables written | macro_series |
| granularity | series |
| publisher cadence | daily (quarterly series ~45d after quarter end) |
| history | 1985 (C&I charge-offs), 1990 (SLOOS) |
| key | FRED_API_KEY |
| schedule here | daily |
| raw archive | `data/raw/fred/` — 45 files, 2 MB |
| last run | 2026-12-21T07:30 — unchanged |
| last success | 2026-12-21T07:30 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| macro_series | fred | 1 | 120,512 | 0.6 |

Endpoints and links in the code:

* <https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}>
* <https://api.stlouisfed.org/fred/series/observations>
* <https://fred.stlouisfed.org/>

How it works, quirks and caveats (module docstring):

```text
FRED (St. Louis Fed) — bank C&I loan performance, SLOOS, credit spreads, rates, cycle drivers.

All series land in macro_series as 'fred:<ID>'. The CSV endpoint is bot-blocked from many hosts;
the JSON API (free key) is used when FRED_API_KEY is set. ICE BofA OAS series only carry ~3 years
of history on FRED since the licence change — use BAA10Y / AAA10Y for long-history spread work.
```

## snc

**Shared National Credit report: criticized and classified syndicated commitments 1989+ (Appendix B)** (`snc`, `src/corpcredit/sources/snc.py`)

| field | value |
|---|---|
| status | active |
| segment | bank_ci |
| landing page | https://www.occ.gov/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html |
| tables written | macro_series |
| granularity | series |
| publisher cadence | annual (report each winter / spring) |
| history | 1989 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/snc/` — 3 files, 1 MB |
| last run | 2026-12-18T21:21 — updated |
| last success | 2026-12-18T21:21 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| macro_series | snc | 1 | 370 | 0.0 |

Endpoints and links in the code:

* <https://www.occ.gov/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html>
* <https://www.occ.gov>

How it works, quirks and caveats (module docstring):

```text
Shared National Credit program report (OCC / Fed / FDIC): classified and criticized syndicated commitments since 1989.

https://www.occ.gov/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html lists
yearly report pages (`…/files/shared-national-credit-report-<YYYY>.html`), each linking one PDF. Appendix B ("Committed and Outstanding
Balances", $ billions) holds the full history since 1989: Special Mention, Substandard, Doubtful, Loss, Total Classified, SM + Classified,
Total Committed, Total Outstanding. The latest report's Appendix B is parsed from the PDF text (pdfplumber); each row is
'<year> $a $b $c $d $e $f $g $h'. SNC = loans ≥ $100m shared by ≥ 3 supervised institutions (≥ $100m threshold since 2018; $20m before).

Output: macro_series `snc:<measure>` (annual, USD bn) and ratios `snc:classified_pct_committed`, `snc:criticized_pct_committed`
(SM + classified). Appendix C (by industry, 2021+) is not parsed yet.
```

## etf-holdings

**Daily ETF holdings (SRLN, FTSL loans by LoanX id; JAAA AAA CLO tranches by CUSIP), archived per day** (`etf_holdings`, `src/corpcredit/sources/etf_holdings.py`)

| field | value |
|---|---|
| status | active |
| segment | bsl |
| landing page | https://www.ssga.com/us/en/intermediary/etfs/state-street-blackstone-senior-loan-etf-srln |
| tables written | loans, loan_observations |
| granularity | fund_holding (loan-level) |
| publisher cadence | daily (archive grows one file per fund per day) |
| history | from first run (2026-11-20) |
| key | none |
| schedule here | daily |
| raw archive | `data/raw/etf_holdings/` — 10 files, 7 MB — daily ETF / CLO holdings snapshots — issuers only publish today's file (back it up; see docs/WORK_COMPUTER.md) |
| last run | 2026-12-21T07:30 — updated |
| last success | 2026-12-21T07:30 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | etf_holdings | 1 | 1,127 | 0.1 |
| loan_observations | etf_holdings | 1 | 3,038 | 0.1 |

Endpoints and links in the code:

* <https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-srln.xlsx>
* <https://www.ftportfolios.com/Retail/Etf/EtfHoldings.aspx?Ticker=FTSL>
* <https://www.janushenderson.com/en-us/investor/product/jaaa-aaa-clo-etf/full-holdings>
* <https://www.ssga.com/us/en/intermediary/etfs/state-street-blackstone-senior-loan-etf-srln>

How it works, quirks and caveats (module docstring):

```text
Daily ETF holdings files — loan-level prices for a few hundred BSL names, keyed by LoanX id, archived every run.

SRLN (State Street Blackstone Senior Loan ETF): xlsx with Name, Identifier (LX…), FIGI, Weight, Coupon, Maturity, Par Value,
Market Value; "As of DD-Mon-YYYY" in the header block. FTSL (First Trust Senior Loan Fund): the holdings page's HTML table
(Security Name, Identifier LX…, CUSIP, Shares/Quantity, Market Value, Weighting); the export button is a JS postback so the
table is parsed instead. Nobody publishes history, so each day's file is kept under data/raw/etf_holdings/<ticker>/<date>.*
and the whole archive is rebuilt into loan_observations (price = market value / par). BKLN's CSV returns 406 to scripts.
JAAA (Janus Henderson AAA CLO ETF, added 2026-12-18): the full-holdings page's HTML table ("Full Portfolio Holdings (As of …)",
Cusip, Quantity (par), Market Value, Weight %), ~680 CLO tranches keyed by CUSIP (`loan_key` 'CUSIP:<cusip>', grain `tranche`,
facility_type `clo_tranche`) — AAA CLO mark-to-market, a CLO-spread / liquidity stress signal. Its `?download` link returns the same page.
```

## nport

**SEC N-PORT bulk: quarterly loan-level holdings of ~250 loan funds (marks, default/PIK/arrears flags, LoanX ids)** (`nport`, `src/corpcredit/sources/nport.py`)

| field | value |
|---|---|
| status | active |
| segment | bsl |
| landing page | https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets |
| tables written | loans, loan_observations |
| granularity | fund_holding (loan-level) |
| publisher cadence | quarterly (SEC posts ~2 months after quarter end) |
| history | 2019Q4 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/nport/` — 29 files, 11,935 MB |
| last run | 2026-11-20T14:59 — updated |
| last success | 2026-11-20T14:59 |
| notes | Public NPORT-P only: one snapshot per fund per quarter. Consumer marketplace loans (ISSUER_TYPE OTHER) excluded. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | nport | 28 | 348,296 | 20.3 |
| loan_observations | nport | 28 | 1,923,695 | 114.5 |

Endpoints and links in the code:

* <https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets>
* <https://www.sec.gov>

How it works, quirks and caveats (module docstring):

```text
SEC Form N-PORT bulk data sets — quarterly loan-level marks for every registered fund that holds corporate loans.

https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets : one zip per quarter 2019q4+ (230-690 MB).
Public NPORT-P filings only (third month of each fund quarter, 60-day lag), so each fund contributes one holdings
snapshot per quarter. Tables used: SUBMISSION (report date), REGISTRANT (CIK, name), FUND_REPORTED_INFO (series,
net assets), FUND_REPORTED_HOLDING (issuer, LEI, CUSIP, balance, fair value, % NAV, asset category, issuer type,
level), IDENTIFIERS (ISIN / LoanX "LX" ids), DEBT_SECURITY (maturity, coupon type, all-in rate, IS_DEFAULT,
interest-in-arrears, PIK flag).

Filter: ASSET_CAT = LON and ISSUER_TYPE = CORP (the other 900k LON rows per quarter are marketplace consumer loans),
balance >= $25k, issuer name not an id string. ~110k holdings per quarter across ~250 loan funds (BKLN, SRLN,
FTSL, Fidelity, Eaton Vance, T. Rowe, Nuveen, Lord Abbett, CION Ares, Carlyle Tactical, KKR, Blackstone, Apollo,
Blue Owl interval funds ...). `loan_key` = LoanX id when present, else CUSIP, else ISIN, else a hash of
issuer + title, so the same loan held by several funds lines up for cross-fund mark dispersion.
The 952 MB holdings TSV is streamed through DuckDB from an extracted temp dir, never loaded whole.
```

## edgar-covenants

**Credit agreement financial covenants from EDGAR EX-10 exhibits (leverage / coverage levels, step-downs, springing, cov-lite)** (`edgar_covenants`, `src/corpcredit/sources/edgar_covenants.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://efts.sec.gov/LATEST/search-index |
| tables written | covenants |
| granularity | borrower |
| publisher cadence | as filed; search refreshed monthly |
| history | 2015 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_covenants/` — 15,787 files, 1,060 MB |
| last run | 2026-12-18T23:01 — updated |
| last success | 2026-12-18T23:01 |
| notes | Latest agreement per company-year; HTML deleted after parsing. Amendments may restate only changed covenants. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| covenants | edgar_covenants | 1 | 9,871 | 1.0 |

Endpoints and links in the code:

* <https://efts.sec.gov/LATEST/search-index>
* <https://www.sec.gov/Archives/edgar/data/{r.cik}/{r.adsh.replace(>

How it works, quirks and caveats (module docstring):

```text
Financial maintenance covenants from credit agreements filed on EDGAR (EX-10 exhibits): type, max / min, level, step-downs, springing.

Why: the engine's cov-lite LGD add-on and any covenant-headroom view need covenant terms; FS&Notes text blocks are truncated, but filers
attach full credit agreements and amendments as EX-10 exhibits to 8-Ks / 10-Qs / 10-Ks.

fetch:
  1. EDGAR full-text search, monthly windows since 2015, one query per (phrase, form): '"credit agreement" "shall not permit" "leverage
     ratio"', '... "coverage ratio"', '"credit agreement" "springing" "leverage ratio"' over 8-K, 10-Q, 10-K; EX-10* exhibits only.
     Hits (CIK, name, adsh, file, file date) accumulate in raw/edgar_covenants/hits.json; later runs search from the newest hit − 45 days.
  2. Per company and calendar year the latest exhibit is downloaded; the cleaned text is kept gzipped in raw/edgar_covenants/text/
     (re-parsable offline; ~15 % of the HTML size), parsed (`extract_covenants`) to raw/edgar_covenants/parsed/<doc>.json, and the HTML
     deleted (CORPCREDIT_KEEP_DOCS=1 keeps it). A doc counts as done once its text is stored; transform re-parses every doc whose parse is
     older than this module, so extractor fixes apply without new downloads.

extract_covenants: every 'shall not permit' / 'will not permit' / 'shall maintain' clause, every capitalised 'Permit the … Ratio' item
under a negative-covenant lead-in, and every '… Leverage / Coverage Ratio … shall not exceed / be less than' sentence (pricing grids carry
no covenant verb, so they are not matched); the covenant metric is the first named within
250 characters (first-lien / senior secured / secured / net / total leverage, interest coverage, fixed charge coverage, minimum liquidity,
minimum EBITDA); comparator from 'greater than / exceed' (max) or 'less than' / 'at least' (min); thresholds are 'x.xx to 1.00' ratios
(0.5–15), percentages (REIT-style leverage) or dollar amounts (liquidity / EBITDA), all in order as `schedule`, the first as `threshold`.
Springing when the clause or the 350 characters before it make the test conditional ('so long as any Revolving Credit Commitment',
'Testing Condition', 'Covenant Trigger Event', 'except during a Suspension Period', a revolver-usage percentage); `applies_to` = revolver
when the condition names the revolving facility or only the Required Revolving Lenders can waive it (revolver-only covenant).
`agreement_cov_lite` = True when every covenant found is springing or revolver-only (nothing protects the term loans).

Limits: amendments often restate only the changed covenant; definitions (EBITDA add-backs) are not parsed; word-form levels ('four and
one-half to one') are missed; pricing grids are not extracted yet.
```

## edgar-debt

**EDGAR financial statement & notes data sets: facility-level debt facts (revolver capacity vs drawn, margins, maturities), 2009+** (`edgar_debt`, `src/corpcredit/sources/edgar_debt.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets |
| tables written | loans, loan_observations |
| granularity | loan (loan-level) |
| publisher cadence | monthly |
| history | 2009 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_debt/` — 82 files, 106 MB |
| last run | 2026-12-18T18:59 — updated |
| last success | 2026-12-18T18:59 |
| notes | Dimensioned XBRL facts per facility (member names are filer-specific). Zips are filtered to debt tags then deleted (CORPCREDIT_KEEP_FSN_ZIPS=1 keeps them). |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | edgar_debt | 1 | 253,152 | 17.7 |
| loan_observations | edgar_debt | 50 | 1,202,472 | 68.1 |

Endpoints and links in the code:

* <https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets>
* <https://www.sec.gov>

How it works, quirks and caveats (module docstring):

```text
EDGAR Financial Statement & Notes data sets — facility-level debt facts (revolver capacity vs drawn, margins, maturities).

https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets : quarterly zips 2009q1-2025q3, then monthly
`YYYY_MM_notes.zip` (≈28 GB in all; 300-700 MB each). Unlike the XBRL frames API (`edgar_revolvers`, company totals only), the notes
sets keep *dimensioned* facts: `num.tsv`/`txt.tsv` rows carry a `dimh` hash that `dim.tsv` resolves to segments such as
`CreditFacility=RevolvingCreditFacility;LineOfCreditFacility=SusserBankCreditAgreement;VariableRate=SecuredOvernightFinancingRateSofr;`
(axis and member names lose their `Axis`/`Member` suffix and namespace prefix).

fetch: each zip is downloaded, filtered to the debt tags below (facts with a facility axis, plus the company-level totals) and joined
to `sub.tsv` (10-K / 10-Q / 20-F / 40-F only, consolidated registrant only). The filtered facts land in `raw/edgar_debt/facts/<period>.parquet`
(a few MB) and the zip is deleted unless CORPCREDIT_KEEP_FSN_ZIPS=1. Published periods are immutable; the two newest are re-checked weekly.

transform: a facility = CIK × the sorted facility-axis members (DebtInstrument, CreditFacility, LongtermDebtType, LineOfCreditFacility,
ShortTermDebtType, LegalEntity, ConsolidatedEntities). Amounts come from facts with no other axis; spreads and fees also from facts with
Range (pricing-grid min/max), VariableRate (reference rate) or filer-specific grid axes.
  loans              one row per facility: facility type / lien / reference rate parsed from member names, latest point spread (or grid
                     minimum), maturity, max capacity or face, covenant text where tagged.
  loan_observations  facility × period end: par = capacity (or face / carrying), funded = drawn (or capacity − remaining, or carrying),
                     utilisation, remaining, letters of credit, stated / effective rate, commitment fee in `extra`.
Limits: tagging is filer-specific (member names are not standardised across companies but are stable within one), text blocks are
truncated in the data set so covenant ratios are only available where a filer tags DebtInstrumentCovenantDescription-type facts.
```

## edgar-events

**EDGAR full-text search: 8-K bankruptcy / triggering-event / forbearance / event-of-default filings per filer (2010+)** (`edgar_events`, `src/corpcredit/sources/edgar_events.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://efts.sec.gov/LATEST/search-index |
| tables written | credit_events |
| granularity | borrower |
| publisher cadence | daily filings; monthly windows refetched for the last 3 months |
| history | 2010 |
| key | none |
| schedule here | daily |
| raw archive | `data/raw/edgar_events/` — 816 files, 71 MB |
| last run | 2026-12-21T07:31 — updated |
| last success | 2026-12-21T07:31 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | edgar_events | 1 | 6,159 | 0.3 |

Endpoints and links in the code:

* <https://efts.sec.gov/LATEST/search-index?q=>
* <https://efts.sec.gov/LATEST/search-index>

How it works, quirks and caveats (module docstring):

```text
EDGAR full-text search (EFTS) — public-borrower credit events as an event stream.

https://efts.sec.gov/LATEST/search-index?q=<phrase>&forms=8-K&dateRange=custom&startdt=YYYY-MM-DD&enddt=YYYY-MM-DD[&from=N]
(JSON, 100 hits/page, no item filter; the quoted phrase must be URL-encoded). We run four queries per month from 2010:
  "Item 1.03"          -> bankruptcy (filter: items contains 1.03)                    event_type bankruptcy_ch11 (chapter from text later)
  "triggering event"   -> Item 2.04 triggering events (acceleration / default)        event_type payment_default
  "forbearance agreement" / "event of default" (items 1.01 / 2.04 / 8.01)            event_type amendment (forbearance) / covenant_breach
Hits carry CIK, display name, SIC, business state, items, adsh and the primary document name. One row per (adsh, event_type).
Monthly windows older than 3 months are immutable; the current and prior month are refetched. ~10 req/s ceiling (SEC policy).
situation-monitor counts these monthly; here they land per filer in `credit_events` so they can be joined to borrower names
in N-PORT / BDC / MSLP (`borrower_key`).
```

## edgar-fundamentals

**EDGAR XBRL frames: annual public-company fundamentals (debt, EBITDA proxy, interest, assets) 2009+** (`edgar_fundamentals`, `src/corpcredit/sources/edgar_fundamentals.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://www.sec.gov/search-filings/edgar-application-programming-interfaces |
| tables written | borrower_financials |
| granularity | borrower |
| publisher cadence | annual (frames fill as 10-Ks arrive) |
| history | 2009 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_fundamentals/` — 204 files, 212 MB |
| last run | 2026-11-20T17:46 — updated |
| last success | 2026-11-20T17:46 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| borrower_financials | edgar_fundamentals | 1 | 129,176 | 7.9 |

Endpoints and links in the code:

* <https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}.json>
* <https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{frame}.json>
* <https://www.sec.gov/search-filings/edgar-application-programming-interfaces>

How it works, quirks and caveats (module docstring):

```text
EDGAR XBRL frames — annual public-company fundamentals (leverage, coverage, size) to ground default rates by financial
characteristics when joined to `edgar_events` bankruptcies.

Frames: https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}.json (duration facts, calendar year) and CY{YYYY}Q4I
(instants). Tags: Revenues (+RevenueFromContractWithCustomerExcludingAssessedTax fallback), OperatingIncomeLoss,
DepreciationDepletionAndAmortization, InterestExpense, NetIncomeLoss; instants Assets, Liabilities, LongTermDebt(+Noncurrent),
DebtCurrent, StockholdersEquity, CashAndCashEquivalentsAtCarryingValue. ~12 requests per year, 2009+. Lands in
`borrower_financials` (cik × fiscal year). EBITDA ≈ operating income + D&A; leverage = debt / EBITDA; coverage = EBITDA / interest.
```

## edgar-petition

**Chapter 11 petition-date revolver balances from bankruptcy 8-Ks (Item 2.04) and first-day declarations** (`edgar_petition`, `src/corpcredit/sources/edgar_petition.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://efts.sec.gov/LATEST/search-index |
| tables written | credit_events |
| granularity | borrower |
| publisher cadence | as filed (follows edgar_events) |
| history | 2010 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_petition/` — 2,433 files, 1,660 MB |
| last run | 2026-12-18T20:26 — updated |
| last success | 2026-12-18T20:26 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | edgar_petition | 1 | 540 | 0.1 |

Endpoints and links in the code:

* <https://efts.sec.gov/LATEST/search-index>
* <https://www.sec.gov/Archives/edgar/data/{r[>

How it works, quirks and caveats (module docstring):

```text
Revolver balances at the chapter 11 petition date, from bankruptcy 8-Ks (Item 2.04) and first-day declarations on EDGAR.

Why: the pre-default CCF study (models/ccf.py) measures drawn amounts at the last 10-Q / 10-K before default, which misses the draws in
the final weeks before a petition. Debtors state the petition-date balances in filings the SEC already holds:
  * the Item 1.03 8-K usually carries Item 2.04 ("the filing of the Chapter 11 Cases constitutes an event of default that accelerated
    … approximately $14.3 million of outstanding principal and approximately $0.4 million of issued but undrawn letters of credit under
    the Revolving ABL Credit Agreement"), and often attaches the first-day declaration or a press release as EX-99.x;
  * later 8-Ks / 10-Qs restate "as of the Petition Date" balances.

Targets: bankruptcy episodes in `edgar_events` (first Item 1.03 filing per company, new episode after 3 years) for companies with
facility-level revolvers in `edgar_debt`. Documents: the Item 1.03 filing's main document and EX-99 exhibits (filing index), plus EDGAR
full-text search hits for "petition date" + revolving / ABL in the company's filings from 20 days before to 150 days after the petition.

Extraction (`extract_candidates`): text is split into clauses (bullets, semicolons, sentences — decimals preserved); a clause is about a
revolver when it names a revolving / ABL / asset-based / borrowing-base / reserve-based facility or line of credit and is not about DIP
or exit financing. Each dollar amount is classed as drawn (outstanding / principal / borrowings / loans), letters of credit, or
commitment / availability. Clauses that also name a term loan with a single amount are flagged `mixed` (revolver + term loan under one
credit agreement) and are not used as revolver draws. Scores: Item 2.04 section +3, "Petition Date" in the clause +2, from the
Item 1.03 filing +1. The best-scoring unmixed clause wins; unmixed revolver clauses with the same top score in the same document
(e.g. ABL and FILO tranches) are summed.

Output: credit_events, event_type `petition_debt`, one row per episode: amount = revolver drawn at petition, extra = letters of credit,
mixed flag, chosen clause, document URL, all candidates.
```

## edgar-plans

**Chapter 11 disclosure statements on EDGAR: class-level estimated plan recoveries (LGD), 2001+** (`edgar_plans`, `src/corpcredit/sources/edgar_plans.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://efts.sec.gov/LATEST/search-index |
| tables written | credit_events, reference_tables |
| granularity | loan |
| publisher cadence | as filed; search refreshed monthly |
| history | 2001 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_plans/` — 1,991 files, 1,619 MB |
| last run | 2026-12-18T19:04 — updated |
| last success | 2026-12-18T19:04 |
| notes | Plan estimates at solicitation, public debtors only. Claims-agent sites are bot-blocked; CourtListener RECAP (token) is the route to private cases. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | edgar_plans | 1 | 5,342 | 0.2 |
| reference_tables | edgar_plans | 1 | 14 | 0.0 |

Endpoints and links in the code:

* <https://efts.sec.gov/LATEST/search-index?q=>
* <https://efts.sec.gov/LATEST/search-index>
* <https://www.sec.gov/Archives/edgar/data/{h[>

How it works, quirks and caveats (module docstring):

```text
Chapter 11 plan recoveries from disclosure statements filed on EDGAR (class-level estimated recovery %, a free LGD source).

The claims-agent sites (Kroll, Stretto, Verita, Angeion) sit behind Cloudflare / reCAPTCHA, so this source uses the copies public
debtors file with the SEC: disclosure statements and plan summaries attached to 8-Ks (EX-99.x, EX-2.x) and to T-3 exchange-offer
filings (EX-99.T3E). EDGAR full-text search finds them:
  https://efts.sec.gov/LATEST/search-index?q="disclosure statement" "projected recovery"&forms=8-K,T-3&dateRange=custom&startdt=2001-01-01&enddt=…
Each exhibit is downloaded once (immutable) and its summary table ("Class | Claim / Interest | Impairment | Estimated Allowed Claims |
Estimated Recovery") parsed: cells are laid out on a column grid (EDGAR HTML splits `$`, number and `%` into separate cells), header rows
are mapped to roles by keyword, and each row starting with a class designation becomes one record; continuation rows are folded in.
Tables in liquidation analyses (hypothetical chapter 7 recoveries) are kept but flagged `scenario = chapter7`.

Output:
  credit_events     one row per (document, class): event_type `plan_recovery`, recovery_rate = midpoint of the estimated range,
                    amount = estimated allowed claims, detail = class + description, extra = range, impairment, claim bucket, doc URL.
                    Bankruptcy counts come from `edgar_events` (event_type `bankruptcy`); this source never adds to them.
  reference_tables  recovery by claim bucket (first lien, second lien, unsecured notes, general unsecured …): mean / sd / n of the
                    latest plan estimate per case, publisher `edgar_ds`.
Limits: public / SEC-reporting debtors only; recoveries are the debtor's plan estimates at solicitation, not realised outcomes.
```

## edgar-revolvers

**EDGAR XBRL frames: public-company revolver capacity vs drawn by quarter (utilisation / CCF evidence, 2009+)** (`edgar_revolvers`, `src/corpcredit/sources/edgar_revolvers.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://www.sec.gov/search-filings/edgar-application-programming-interfaces |
| tables written | loans, loan_observations |
| granularity | borrower |
| publisher cadence | quarterly (frames update as filings arrive) |
| history | 2009 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_revolvers/` — 349 files, 11 MB |
| last run | 2026-11-20T16:33 — updated |
| last success | 2026-11-20T16:33 |
| notes | Company-level totals only; facility-level facts are dimensioned (FS&Notes). Utilisation = drawn / capacity. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | edgar_revolvers | 1 | 3,275 | 0.2 |
| loan_observations | edgar_revolvers | 1 | 20,455 | 0.5 |

Endpoints and links in the code:

* <https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}Q{N}I.json>
* <https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{y}Q{q}I.json>
* <https://www.sec.gov/search-filings/edgar-application-programming-interfaces>

How it works, quirks and caveats (module docstring):

```text
EDGAR XBRL frames — public-company revolver capacity vs drawn, a utilisation / CCF panel 2009+.

https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}Q{N}I.json returns every filer's non-dimensioned instant fact for
that calendar quarter. Tags: LineOfCreditFacilityMaximumBorrowingCapacity (commitment), LineOfCreditFacilityRemainingBorrowingCapacity
(undrawn), LongTermLineOfCredit / LineOfCredit / LineOfCreditFacilityFairValueOfAmountOutstanding (drawn). Only company-level totals
(facility-level facts are dimensioned and live in the FS&Notes data sets). ~200-500 filers per quarter per tag. One `loans` row per
CIK (revolver) and one `loan_observations` row per CIK × quarter with par = capacity, funded = drawn (= capacity - remaining when
drawn is not tagged), utilisation in `extra`. The 2020Q1-Q2 draw-down spike is the public CCF stress evidence.
```

## exim

**EXIM Bank authorizations: deal-level exposure, disbursement and outstanding (utilisation), FY2007+** (`exim`, `src/corpcredit/sources/exim.py`)

| field | value |
|---|---|
| status | active |
| segment | large_corporate |
| landing page | https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025 |
| tables written | loans |
| granularity | facility (loan-level) |
| publisher cadence | quarterly |
| history | FY2007 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/exim/` — 2 files, 20 MB |
| last run | 2026-11-20T15:38 — updated |
| last success | 2026-11-20T15:38 |
| notes | No claims or default field; use for EAD / utilisation by program and term. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | exim | 1 | 53,062 | 2.5 |

Endpoints and links in the code:

* <https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025>
* <https://img.exim.gov/s3fs-public/dataset/vbhv-d8am/data-gov_fy26-q3.csv>
* <https://img\.exim\.gov/[^>

How it works, quirks and caveats (module docstring):

```text
Export-Import Bank authorizations (data.gov) — deal-level guarantees, insurance, loans and working-capital facilities since
FY2007 with approved, disbursed, undisbursed and outstanding exposure (utilisation evidence for EAD), term, borrower / lender /
exporter names, NAICS, direct-loan rate. No claims / default field is published. https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025
```

## bdc

**SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates)** (`bdc`, `src/corpcredit/sources/bdc.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets |
| tables written | loans, loan_observations, macro_series |
| granularity | fund_holding (loan-level) |
| publisher cadence | monthly (SEC refresh); filings quarterly |
| history | 2022-08 reporting periods (10-K comparatives reach back one year) |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/bdc/` — 24 files, 506 MB |
| last run | 2026-12-18T21:04 — updated |
| last success | 2026-12-18T21:04 |
| notes | Identifier text parsed heuristically; non-accrual from the identifier text or the XBRL footnotes on each holding (datasets/num.tsv). |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | bdc | 1 | 373,559 | 21.9 |
| loan_observations | bdc | 1 | 800,270 | 26.4 |
| macro_series | bdc | 1 | 2,250 | 0.0 |

Endpoints and links in the code:

* <https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets>
* <https://www.sec.gov>

How it works, quirks and caveats (module docstring):

```text
SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; it is
flagged from the identifier text or from the XBRL footnotes attached to the holding's facts
(datasets/num.tsv, `footnote_nonaccrual`), and filers' company-level non-accrual tags become per-BDC and
all-BDC series in `macro_series` (`bdc_nonaccrual:*`). Fair value / cost carry two labels across files
('Initial fair value of Investment' / 'Adjusted cost basis' vs 'Investment Owned, Fair Value' / '..., Cost');
prices are suppressed for undrawn commitments, par not in cost units and filing-wide scale errors.
The whole history is rebuilt on every run (fast: the files are small) so comparatives restated in later
filings win. See docs/sources.md for counts and caveats.
```

## courtlistener-bk

**CourtListener bulk dockets: business bankruptcy filings in all US bankruptcy courts (2010+), for private-borrower name matching** (`courtlistener_bk`, `src/corpcredit/sources/courtlistener_bk.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://www.courtlistener.com/help/api/bulk-data/ |
| tables written | credit_events |
| granularity | borrower |
| publisher cadence | quarterly bulk snapshot |
| history | 2010 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/courtlistener_bk/` — 2 files, 8 MB |
| last run | 2026-12-18T21:09 — updated |
| last success | 2026-12-18T21:09 |
| notes | Bulk files are public (no token). Chapter is not in the dockets file. Single-threaded bzip2: the filter pass takes ~20-40 min. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | courtlistener_bk | 17 | 183,767 | 16.3 |

Endpoints and links in the code:

* <https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data/>
* <https://com-courtlistener-storage.s3-us-west-2.amazonaws.com>
* <https://www.courtlistener.com/help/api/bulk-data/>
* <https://www.courtlistener.com/docket/{i}/{s>

How it works, quirks and caveats (module docstring):

```text
Business bankruptcy filings from CourtListener's public bulk data (all US bankruptcy courts), for name-matching private borrowers.

https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data/ (public S3 listing, no token): quarterly
`dockets-<YYYY-MM-DD>.csv.bz2` (~5 GB compressed; every docket CourtListener holds, federal and state) and `courts-<date>.csv.bz2`
(court ids; jurisdiction `FB` = the 95 federal bankruptcy courts). Bankruptcy dockets come from PACER RSS feeds and RECAP uploads.

fetch: the newest dockets file is streamed through `bzcat` and Python's csv reader (constant memory; DuckDB buffers a piped CSV whole
and ran out of memory at 19 GB) and filtered to
bankruptcy courts, filed since 2010, main cases only (no 'X v. Y' adversary proceedings) and debtor names that look like businesses
(Inc / LLC / Corp / LP / Holdings …). The filtered extract lands in `raw/courtlistener_bk/bk_business_<date>.parquet`; the 5 GB file is
deleted unless CORPCREDIT_KEEP_BULK=1. Single-threaded bzip2 makes the pass ~20-40 minutes.

transform: `credit_events`, event_type `bankruptcy_filing`, borrower_name = debtor (from case_name), borrower_key = normalised name,
event_date = date filed, extra = court, district state, docket number, PACER case id, CourtListener URL, and
`fjc_join_key` ('<FJC district>:<yy><5-digit seq>') to join the FJC IDB case record (chapter, size band, disposition). Chapter is not in the dockets
file (business cases are mostly chapter 11 or 7); joint-administration cases appear once per debtor entity.
```

## courtlistener-cases

**Private bankruptcy case outcomes and RECAP plan / first-day documents via the CourtListener API (budgeted)** (`courtlistener_cases`, `src/corpcredit/sources/courtlistener_cases.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://www.courtlistener.com/help/api/rest/ |
| tables written | credit_events |
| granularity | borrower |
| publisher cadence | daily, ~100 dockets / day within the API budget |
| history | 2018 |
| key | COURTLISTENER_TOKEN |
| schedule here | daily |
| raw archive | `data/raw/courtlistener_cases/` — 174 files, 7 MB — CourtListener API pulls — rebuilding costs weeks of the 125-requests/day budget (back it up; see docs/WORK_COMPUTER.md) |
| last run | 2026-12-21T07:33 — updated |
| last success | 2026-12-21T07:33 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | courtlistener_cases | 1 | 118 | 0.0 |

Endpoints and links in the code:

* <https://www.courtlistener.com/help/api/rest/>
* <https://www.courtlistener.com/docket/{meta[>

How it works, quirks and caveats (module docstring):

```text
Private-company bankruptcy case outcomes (and any RECAP plan / first-day documents) via the CourtListener API, within a daily budget.

Needs COURTLISTENER_TOKEN (.env). The account allows 5 requests / minute, 50 / hour, 125 / day; every call goes through
`corpcredit.courtlistener.CourtListenerClient` (persistent budget, default cap 110 / day). One request per docket:
`docket-entries/?docket=<id>&page_size=100&order_by=date_filed` returns each entry's date and description with its nested RECAP
documents (short description, availability, plain_text when someone has bought the PDF into RECAP). Long dockets cost one more page
(capped at 2 pages per docket per run).

Queue (state in raw/courtlistener_cases/queue.json; processed dockets are never refetched):
  1. CourtListener dockets matched to MSLP borrowers (`mslp_match`),
  2. CourtListener business cases since 2018 joined to FJC as chapter 11 with estimated liabilities ≥ $10m (bands F+), newest first.
Each run processes the queue until the day's budget is used (BudgetExhausted) — the daily job therefore advances ~100 cases / day.

transform:
  bankruptcy_outcome (credit_events, one per docket): outcome from entry / document descriptions — plan_confirmed ('order confirming
    … plan'), sale_363 ('order approving / authorizing … sale'), converted_ch7, no_distribution ('report of no distribution', 'no
    asset'), dismissed ('order dismissing', structured dismissal) — the strongest outcome found wins (confirmed > sale > converted >
    no_distribution > dismissed); resolution_date = date of that entry; extra lists every outcome seen with dates.
  plan_recovery rows when a disclosure statement / plan is in RECAP (parsed with `edgar_plans.parse_text_document`), and
  petition_debt rows from first-day declarations (`edgar_petition.extract_candidates`).
Joint administration: subsidiary dockets often carry only the petition; the lead case holds the plan. Outcomes on a subsidiary
docket are therefore often 'unknown' — the lead docket number appears in the 'Order … Joint Administration' entry (`extra.lead_hint`).
```

## fjc-bankruptcy

**FJC Integrated Database: business bankruptcy cases FY2008+ (chapter, size bands, small business, prepack, disposition)** (`fjc_bankruptcy`, `src/corpcredit/sources/fjc_bankruptcy.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present |
| tables written | credit_events, macro_series |
| granularity | borrower |
| publisher cadence | quarterly (cpbank18on); cpbank08to17 static |
| history | 2008 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/fjc_bankruptcy/` — 3 files, 918 MB |
| last run | 2026-12-18T21:11 — updated |
| last success | 2026-12-18T21:11 |
| notes | No debtor names; join to courtlistener_bk on district + docket. Deflate64 zips streamed with `unzip -p`. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | fjc_bankruptcy | 19 | 234,119 | 11.8 |
| macro_series | fjc_bankruptcy | 1 | 1,125 | 0.0 |

Endpoints and links in the code:

* <https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present>
* <https://www.fjc.gov/sites/default/files/idb/textfiles/>

How it works, quirks and caveats (module docstring):

```text
FJC Integrated Database — bankruptcy cases filed, terminated and pending, FY2008 to present (case level, no debtor names).

https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present : tab-delimited text in two zips,
`textfiles/cpbank08to17.zip` (1.5 GB, static) and `textfiles/cpbank18on_0.zip` (0.9 GB, refreshed quarterly). Codebook:
`codebooks/Bankruptcy IDB Online Codebook rev 02282023.pdf`. The zips use Deflate64 ("enhanced-64k"), which Python's zipfile cannot read:
they are streamed through `unzip -p`. One row per case per snapshot (SNAPSHOT); the latest snapshot per CASEKEY is kept.

Kept: business debtors only — DBTRTYP u (corporation / LLC / LLP) or p (partnership), or NTRDBT b (business debts) when the debtor is not
an individual — filed since 2008. Fields: chapter at filing and now (ORGFLCHP / CRNTCHP, subchapter V in *SUBCHP), small-business and
prepackaged flags, estimated liabilities / assets bands (letters A–M for cases filed since 2007-12: E $1–10m, F $10–50m, G $50–100m,
H $100–500m, I $500m–1bn, J/K > $1bn), scheduled total assets / liabilities when filed, nature of business, debtor county, final
disposition (D1FDSP: A discharge … K dismissed …) and closing date.

Join to CourtListener (`courtlistener_bk`): `extra.join_key` = '<FJC district code>:<DOCKET>' where DOCKET = 2-digit year + 5-digit
sequence ('1:23-bk-10123' in district 3E -> '3E:2310123'); `courtlistener_bk` writes the same key from its courts file's `fjc_court_id`.

Output: credit_events (event_type `bankruptcy_case`, no names) and macro_series monthly counts (`fjc_bk:*`): business chapter 7,
chapter 11, subchapter V, chapter 11 with estimated liabilities ≥ $10m and ≥ $100m.
```

## mslp

**Fed Main Street Lending Program: 1,835-loan 2020 tape + MS Facilities LLC charge-off anchors** (`mslp`, `src/corpcredit/sources/mslp.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://www.federalreserve.gov/publications/2021-reports-to-congress-in-response-to-covid-19.htm |
| tables written | loans, reference_tables |
| granularity | loan (loan-level) |
| publisher cadence | static (tape final 2021-04); LLC statements annual |
| history | 2020 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/mslp/` — 1 files, 0 MB |
| last run | 2026-12-18T20:58 — updated |
| last success | 2026-12-18T20:58 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | mslp | 1 | 1,831 | 0.2 |
| credit_events | mslp_match | 1 | 64 | 0.0 |
| reference_tables | mslp | 1 | 13 | 0.0 |

Endpoints and links in the code:

* <https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx>
* <https://www.federalreserve.gov/publications/2021-reports-to-congress-in-response-to-covid-19.htm>

How it works, quirks and caveats (module docstring):

```text
Federal Reserve Main Street Lending Program — the 1,835-loan transaction tape (2020 originations) plus facility-level
performance from the MS Facilities 2020 LLC audited statements.

Tape: https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx (final; the Board
stopped transaction-level disclosure after April 2021). Fields: facility (MSNLF / MSPLF / MSELF / NONLF), lender, borrower name
and city/state, origination and participation dates, loan principal, participation principal, maturity, rate, fee.
Performance was never published per loan; the LLC statements give cumulative charge-offs and the allowance by facility. Those
anchors are keyed into reference_tables (stress_anchor) here so the cohort's ~7-8 % cumulative loss can be used as a mid-market
2020-vintage check. Borrower names are real, so this tape can be matched to bankruptcy / UCC / WARN events downstream.
```

## warn

**WARN Act layoff / closure notices, ~40 states (Big Local News consolidated file)** (`warn`, `src/corpcredit/sources/warn.py`)

| field | value |
|---|---|
| status | active |
| segment | middle_market |
| landing page | https://github.com/biglocalnews/warn-github-flow |
| tables written | credit_events, macro_series |
| granularity | borrower |
| publisher cadence | every few hours (upstream); daily here |
| history | varies by state (most 2016+) |
| key | none |
| schedule here | daily |
| raw archive | `data/raw/warn/` — 1 files, 8 MB |
| last run | 2026-12-21T07:31 — unchanged |
| last success | 2026-12-21T07:31 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | warn | 1 | 52,386 | 3.1 |
| macro_series | warn | 1 | 926 | 0.0 |

Endpoints and links in the code:

* <https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv>
* <https://github.com/biglocalnews/warn-github-flow>

How it works, quirks and caveats (module docstring):

```text
WARN Act notices (plant closings / mass layoffs, 60-day advance notice) — consolidated across ~40 states by Big Local News (Stanford).

Big Local News' open pipeline (github.com/biglocalnews/warn-scraper → warn-transformer → warn-github-flow) scrapes state WARN pages every
few hours and commits a standardised file to the `transformer` branch:
https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv (~8 MB,
~60k notices; columns hash_id, postal_code, company, location, notice_date, effective_date, jobs, is_temporary, is_closure, is_amendment).
State coverage starts at different dates (CA, TX, IL, GA largest), so national counts mix coverage changes with layoffs.

Output: credit_events event_type `warn_notice` (amount = jobs, detail = closure / layoff, borrower_key = norm_name without spaces — joins
to CourtListener / MSLP / CT UCC names), and macro_series `warn:notices` / `warn:jobs` monthly (all states in the file).
```

## edgar-sic

**EDGAR financial statement data sets: CIK -> SIC / state / FYE for XBRL filers** (`edgar_sic`, `src/corpcredit/sources/edgar_sic.py`)

| field | value |
|---|---|
| status | active |
| segment | reference |
| landing page | https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets |
| tables written | entities |
| granularity | borrower |
| publisher cadence | quarterly |
| history | 2009 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/edgar_sic/` — 11 files, 871 MB |
| last run | 2026-11-20T17:47 — updated |
| last success | 2026-11-20T17:47 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| entities | edgar_sic | 1 | 13,545 | 0.4 |

Endpoints and links in the code:

* <https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets>
* <https://www.sec.gov>

How it works, quirks and caveats (module docstring):

```text
EDGAR Financial Statement Data Sets `sub.tsv` — CIK → SIC, state, fiscal-year end for every XBRL filer (the frames API carries
no industry code). https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets : quarterly zips (~65 MB);
we take one zip every 8 quarters from 2010 plus the latest two, union the submissions and keep the latest row per CIK.
Lands in `entities` (entity_id = CIK).
```

## nrsro-ex1

**Form NRSRO Exhibit 1: agency-official 1/3/10-year transition + default matrices (Moody's, S&P, Fitch)** (`nrsro_ex1`, `src/corpcredit/sources/nrsro_ex1.py`)

| field | value |
|---|---|
| status | active |
| segment | reference |
| landing page | https://www.sec.gov/ocr/ocr-current-nrsros.html |
| tables written | reference_tables |
| granularity | reference_table |
| publisher cadence | annual (March) |
| history | cohorts from 2015-12-31 (10-year) in the 2026 edition; add older filings to FILINGS |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/nrsro_ex1/` — 3 files, 2 MB |
| last run | 2026-11-20T14:57 — updated |
| last success | 2026-11-20T14:57 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| reference_tables | nrsro_ex1 | 1 | 25,273 | 0.2 |

Endpoints and links in the code:

* <https://www.sec.gov/Archives/edgar/data/1698547/000119312526133970/d113944dex99e1nrsro.pdf>
* <https://www.sec.gov/Archives/edgar/data/1650548/000165054826000001/Ex1_Mar2026.pdf>
* <https://www.sec.gov/Archives/edgar/data/1652282/000110465926036549/tm269846d1_ex99-e1.pdf>
* <https://www.sec.gov/ocr/ocr-current-nrsros.html>

How it works, quirks and caveats (module docstring):

```text
Form NRSRO Exhibit 1 — official 1-/3-/10-year transition and default matrices every rating agency files each March.

EDGAR form type NRSRO-CE, exhibit "EX-99.E1". Moody's (CIK 1698547), S&P (1650548), Fitch (1652282) et al.
Each PDF holds, per asset class (Financial Institutions, Insurance, Corporate Issuers, RMBS, CMBS, CLO, other
ABS, sovereigns...), three matrices: cohort as of 12/31/Y-h -> ratings as of 12/31/Y, plus Default / Paid Off /
Withdrawn (other) columns and the number of ratings outstanding. Point-in-time cohorts, not long-run averages.

Parsing: pdfplumber words with x-positions. The header row that lists the rating symbols fixes the column
centres; every percentage on a data row is snapped to the nearest centre (S&P and Fitch print blanks for zeros,
so plain text splitting cannot recover the columns; Moody's prints every cell). Lands in `reference_tables`
with table_kind transition_{h}y_cohort, universe per asset class, value in percent, n_obs = ratings outstanding.
```

## rating-history

**Rule 17g-7 rating action histories (ROCR XBRL): Egan-Jones obligor and instrument ratings 2011+, one-year transition matrix** (`rating_history`, `src/corpcredit/sources/rating_history.py`)

| field | value |
|---|---|
| status | active |
| segment | reference |
| landing page | https://www.sec.gov/structureddata/rss-feeds-submitted-by-nrsros |
| tables written | ratings, reference_tables |
| granularity | borrower |
| publisher cadence | daily (agency files); actions published with a 12-month lag |
| history | 2011 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/rating_history/` — 1 files, 13 MB |
| last run | 2026-12-18T21:15 — updated |
| last success | 2026-12-18T21:15 |
| notes | Internal use only (agency terms). Egan-Jones open; Moody's / S&P / Fitch / DBRS need a free login and a headless browser. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| ratings | rating_history | 2 | 880,831 | 4.7 |
| reference_tables | rating_history | 1 | 44 | 0.0 |

Endpoints and links in the code:

* <https://17g7-xbrl.egan-jones.com/download-xbrl>
* <http://xbrl.sec.gov/ratings/2015-03-31>
* <http://xbrl.sec.gov/ratings/2015-03-31}>
* <https://www.sec.gov/structureddata/rss-feeds-submitted-by-nrsros>

How it works, quirks and caveats (module docstring):

```text
Rating action histories published under SEC Rule 17g-7(b) (ROCR XBRL), starting with Egan-Jones (open download).

https://17g7-xbrl.egan-jones.com/download-xbrl returns one zip (~13 MB) of per-entity XBRL files in the SEC ROCR 2015 taxonomy
(namespace http://xbrl.sec.gov/ratings/2015-03-31): `<NAME>-OBLIGOR.xml` (r:OD: OBNAME, OI id, OSC sector; r:ORD actions) and
`<NAME>-ISSUER.xml` (r:ISD: ISSNAME; r:IND instruments with CUSIP / INSTNAME; r:INRD actions). Each action: R rating, RAD date, RAC
action class (NW new, UP upgrade, DG downgrade, WO / WD withdrawn, WE / HS other), OAN 'Affirm', WST outlook / watch, RTT Long- / Short-term.
Rule 17g-7 publishes actions 12 months after they occur, so the history ends a year before the file date. Terms: internal use only —
the data stays under data/ (git-ignored) and is not redistributed. Moody's / S&P / Fitch / DBRS publish the same taxonomy behind a free
login (headless browser needed); KBRA via a signed page link. Add them as further entries in AGENCIES.

Output:
  ratings           every long-term action (obligor ratings rating_type 'issuer'; instrument ratings 'instrument' with CUSIP),
                    rating_num on the common 1..21 scale (schema.rating_to_num), action new / upgrade / downgrade / affirm / withdraw / default.
  reference_tables  one-year cohort transition matrix from obligor histories (annual cohorts starting each 1 January 2012..; rating at the
                    cohort date = latest action on or before it; end state = latest action within 12 months, 'D' if any default rating
                    (D / SD / RD) occurred, 'NR' if withdrawn; 'D' also when a bankruptcy filing matched on the normalised name falls in the year, because Egan-Jones
                    withdraws rather than downgrading to D after a filing): table_kind transition_1y, publisher egan_jones, universe egan_jones_corporate,
                    from / to on the letter scale without modifiers (AAA AA A BBB BB B CCC), value = share of the cohort, n_obs = cohort count.
```

## refs

**Published calibration anchors (S&P/Moody's/Basel/Fed/academic) keyed into reference_tables** (`refs`, `src/corpcredit/sources/refs.py`)

| field | value |
|---|---|
| status | active |
| segment | reference |
| landing page | docs/research/calibration_parameters.md |
| tables written | reference_tables |
| granularity | reference_table |
| publisher cadence | manual (annual studies each spring) |
| history | 1981 (S&P), 1983 (Moody's) |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/refs/` — 0 files, 0 MB |
| last run | 2026-12-18T19:19 — updated |
| last success | 2026-12-18T19:19 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| reference_tables | refs | 1 | 155 | 0.0 |

How it works, quirks and caveats (module docstring):

```text
Published reference parameters -> reference_tables.

Reads src/corpcredit/reference/parameters.json (hand-keyed from the studies catalogued in
docs/research/calibration_parameters.md) and flattens it into one long table so every default the
models use can be queried with its publisher, edition, universe and sample window. No network.
```

## cdfi

**CDFI Fund TLR: ~1M loan-level CDFI loans per year with rate, term, NAICS and loan_status (FY2015, FY2018+)** (`cdfi`, `src/corpcredit/sources/cdfi.py`)

| field | value |
|---|---|
| status | active |
| segment | small_business |
| landing page | https://www.cdfifund.gov/documents/data-releases |
| tables written | loans, credit_events |
| granularity | loan (loan-level) |
| publisher cadence | annual (~December) |
| history | FY2015 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/cdfi/` — 12 files, 379 MB |
| last run | 2026-11-20T15:42 — updated |
| last success | 2026-11-20T15:42 |
| notes | org_id masked per release: no cross-year linking. Charge-offs under-reported in-year. |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | cdfi | 6 | 1,590,003 | 29.8 |
| credit_events | cdfi | 6 | 383,486 | 2.9 |

Endpoints and links in the code:

* <https://www.cdfifund.gov/documents/data-releases>
* <https://www.cdfifund.gov>

How it works, quirks and caveats (module docstring):

```text
CDFI Fund Transaction Level Report (TLR) public releases — ~1M loan-level records per fiscal year from certified CDFIs.

https://www.cdfifund.gov/documents/data-releases : one zip per FY (FY2015, FY2018-FY2022 online; `tlr_fyNN_release.csv`
~300 MB) with masked org_id, trans_id, original amount, FIPS, investee type (BUS business / IND individual / CDFI), origination
date, purpose, interest rate and type, points / fees, amortisation type, term, guarantee, NAICS name, business age, entity
structure, **loan_status** (ACTIVE / CLOSED / SOLD / CHARGEDOFF / REFIN / RESTRUCT), revenue, project cost.

We keep business-purpose loans (investee_type BUS, purpose not home-purchase/consumer), one `loans` row per
(fiscal year, org_id, trans_id) — org_ids are masked per release, so cross-year linking is not attempted — and a charge_off /
payoff / restructure event from loan_status (event dated to the fiscal-year end since no event date is reported). Charge-offs
are known to be under-reported in-year; use rates by origination vintage with that caveat.
```

## census-bds

**Census Business Dynamics Statistics: employer-firm death rates by sector × size and sector × age, 1978+ (private-firm default proxy)** (`census_bds`, `src/corpcredit/sources/census_bds.py`)

| field | value |
|---|---|
| status | active |
| segment | small_business |
| landing page | https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html |
| tables written | macro_series, reference_tables |
| granularity | series |
| publisher cadence | annual (new vintage each autumn) |
| history | 1978 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/census_bds/` — 3 files, 3 MB |
| last run | 2026-12-18T21:17 — updated |
| last success | 2026-12-18T21:17 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| reference_tables | census_bds | 1 | 190 | 0.0 |
| macro_series | census_bds | 1 | 15,940 | 0.3 |

Endpoints and links in the code:

* <https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html>
* <https://www2.census.gov/programs-surveys/bds/tables/time-series/>

How it works, quirks and caveats (module docstring):

```text
Census Business Dynamics Statistics (BDS): employer-firm death rates by sector × firm size and sector × firm age, 1978+.

https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html lists bulk CSVs
`https://www2.census.gov/programs-surveys/bds/tables/time-series/<vintage>/bds<vintage>_sec_fz.csv` (2-digit NAICS sector × firm size)
and `..._sec_fa.csv` (sector × firm age). The Census API (api.census.gov/data/timeseries/bds) now requires a key, the CSVs do not.
Columns used: year, sector, fsize / fage, firms, firmdeath_firms (firms that exited in the 12 months to March of `year`).

death rate = firmdeath_firms(t) / firms(t−1) — the stock of firms at risk at the start of the window (first year: / (firms + deaths)).
A firm death is the exit of every establishment of the firm: voluntary closures and sales as well as failures, so this is an upper-bound
proxy for private-firm default, most informative for small firms (sizes a–d) and young firms where SBA-style lending sits.

Output: macro_series `bds:death_rate:sector=<s>:fsize=<code>` and `...:fage=<code>` (annual, percent); reference_tables
table_kind `firm_exit_rate`, universe `us_employer_firms`, from_rating '<sector>|<fsize>' with value = 1979–latest mean, extra = latest,
2009 and 2020 values, so the engine's small-business segment can use a sector × size PD prior.
```

## ct-ucc

**Connecticut lien filings: UCC financing statements (lender of record) and tax liens against businesses (active snapshot)** (`ct_ucc`, `src/corpcredit/sources/ct_ucc.py`)

| field | value |
|---|---|
| status | active |
| segment | small_business |
| landing page | https://data.ct.gov/Business/Uniform-Commercial-Code-UCC-Lien-Filings/xfev-8smz |
| tables written | credit_events |
| granularity | borrower |
| publisher cadence | nightly (snapshot of active liens) |
| history | active liens only |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/ct_ucc/` — 1 files, 357 MB |
| last run | 2026-12-18T21:23 — updated |
| last success | 2026-12-18T21:23 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| credit_events | ct_ucc | 2 | 418,791 | 21.0 |

Endpoints and links in the code:

* <https://data.ct.gov/resource/xfev-8smz.json>
* <https://data.ct.gov/Business/Uniform-Commercial-Code-UCC-Lien-Filings/xfev-8smz>

How it works, quirks and caveats (module docstring):

```text
Connecticut Secretary of the State lien filings (UCC financing statements, federal / state / municipal tax liens) — business debtors.

Socrata dataset `xfev-8smz` on data.ct.gov (free, no key): https://data.ct.gov/resource/xfev-8smz.json — ~850k ACTIVE liens (lapsed
ones drop out, so this is a snapshot, not a history); the bulk CSV export returns 410, so the SODA API is paged ($limit 50,000, ordered
by id). Columns: debtor business name / address, secured party, `tx_lien_descript` (OFS = UCC financing statement, IRS, LABOR,
MUNICIPAL, DEPT REV SERVS, STATE, JUDGMENT…), `cd_flng_type` (ORIG FIN STMT, AMENDMENT, RELEASE…), dt_accept, dt_lapse.

Output (credit_events, business debtors only, original filings — releases / withdrawals / terminations dropped):
  tax_lien                 IRS, CT Labor (unemployment tax), Revenue Services, state, municipal liens and judgments / attachments — a
                           distress signal for private borrowers (detail = lien type, extra = filer, filing type, lapse date).
  ucc_financing_statement  UCC-1 filings: extra.secured_party = the lender of record — identifies lenders and lender switches.
borrower_key uses `courtlistener_bk.norm_name` with spaces removed, so names join to CourtListener / MSLP / desk tapes the same way.
Template for other states (TX bulk $1,150 + daily updates; ID $125 bi-weekly; most others pay-per-search).
```

## sba

**SBA 7(a) + 504 FOIA loan tapes (loan-level, charge-offs with amounts, 1991+)** (`sba`, `src/corpcredit/sources/sba.py`)

| field | value |
|---|---|
| status | active |
| segment | small_business |
| landing page | https://data.sba.gov/dataset/7a-504-foia |
| tables written | loans, credit_events |
| granularity | loan (loan-level) |
| publisher cadence | quarterly |
| history | FY1991 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/sba/` — 8 files, 1,023 MB |
| last run | 2026-11-20T14:55 — updated |
| last success | 2026-11-20T14:55 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | sba | 1 | 1,895,343 | 159.0 |
| credit_events | sba | 1 | 1,535,819 | 70.4 |

Endpoints and links in the code:

* <https://data.sba.gov/dataset/7a-504-foia>

How it works, quirks and caveats (module docstring):

```text
SBA 7(a) and 504 FOIA loan tapes — the only free loan-level US commercial credit dataset with realised losses.

https://data.sba.gov/dataset/7a-504-foia : six CSVs (7(a) by approval-FY block, 504 in two blocks), ~2.1M loans
FY1991 to date, refreshed quarterly with a new `asof_YYMMDD` suffix. Fields include gross approval, SBA guaranteed
share, approval and first-disbursement dates, initial rate (fixed/variable), term, NAICS, borrower state/county,
lender, business age/type, LoanStatus (PIF, CHGOFF, CANCLD, EXEMPT = open, COMMIT), PaidInFullDate,
ChargeOffDate, GrossChargeOffAmount, RevolverStatus.

We emit `loans` (funded loans only: status PIF / CHGOFF / EXEMPT) and `credit_events` (charge_off with loss amount
and date; payoff with date). Charge-off is SBA's post-liquidation figure, i.e. close to net loss on the whole
loan (guaranteed + unguaranteed), so recovery_rate = 1 - GrossChargeOffAmount / GrossApproval is a lower bound
on the true LGD-basis recovery (balance at default < approval). Open loans carry no delinquency state: the right
framing downstream is competing risks (PIF vs CHGOFF vs censored).
```

## ssbci

**Treasury SSBCI 1.0 + 2.0 transaction datasets (small-business loans with loss fields)** (`ssbci`, `src/corpcredit/sources/ssbci.py`)

| field | value |
|---|---|
| status | active |
| segment | small_business |
| landing page | https://home.treasury.gov/policy-issues/small-business-programs/state-small-business-credit-initiative-ssbci |
| tables written | loans, credit_events |
| granularity | loan (loan-level) |
| publisher cadence | annual (2.0 reports ~August) |
| history | 2011 |
| key | none |
| schedule here | monthly |
| raw archive | `data/raw/ssbci/` — 2 files, 9 MB |
| last run | 2026-11-20T15:39 — updated |
| last success | 2026-11-20T15:39 |

Rows in the warehouse:

| table | source partition | files | rows | MB |
|---|---|---|---|---|
| loans | ssbci | 1 | 30,178 | 1.1 |
| credit_events | ssbci | 1 | 212 | 0.0 |

Endpoints and links in the code:

* <https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv>
* <https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx>
* <https://home.treasury.gov/policy-issues/small-business-programs/state-small-business-credit-initiative-ssbci>

How it works, quirks and caveats (module docstring):

```text
Treasury State Small Business Credit Initiative — transaction-level small-business loans and investments with loss fields.

SSBCI 1.0 (2011-2016): https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv — 21,962 rows (20,339 loans /
1,623 VC) with amount, guarantee / collateral support, NAICS, zip, revenue, FTE, lender name/type, `optional_active` and
`optional_dollars_lost`. SSBCI 2.0 (2022-2024 annual reports): https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx
— 11,168 rows with Loan Type, Loan Term, Interest Rate Variability, Security Type, revenue, FTE and `SSBCI Funds Lost`.
Borrower names are removed. Loans (not VC) land in `loans`; rows with a reported loss land in `credit_events` as charge_off
(loss_amount = funds lost; recovery_rate relative to the SSBCI-supported amount, a lower bound).
```

