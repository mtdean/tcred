# corp-credit — corporate loan credit performance data + loan-level portfolio Monte Carlo

Sibling of `../oil-and-gas` for the corporate side of the ABF book: single-name middle-market /
direct-lending loans and broadly syndicated loans. Pulls every public source of corporate loan
credit performance into a Parquet + DuckDB warehouse, and (phase 2) runs grounded Monte Carlo on
PD / EAD / LGD / migration / prepayment per loan to produce loss and return distributions,
diversification metrics and trend forecasts.

```
corpcredit list                 # sources and status
corpcredit update               # fetch + transform every active source (incremental)
corpcredit update bdc --force   # rebuild one source
corpcredit status               # rows per table / source
corpcredit sql "select ..."     # query the warehouse
corpcredit simulate --tape examples/tape_example.json --scenario severe --sims 5000 --json out.json --html out.html
corpcredit nowcast             # systematic credit factor Z_t: default-implied (C&I charge-offs 1985+) + indicator composite; enables --scenario current
corpcredit calibrate           # grounding checks on the loaded panels: SBA implied rho, SBA 5y PD model AUC, severity by year
corpcredit distributions --html reports/distributions.html   # PD by characteristic (SBA, N-PORT, BDC), seasoning, LGD fits, factor shape, revolver utilisation
corpcredit export-dashboard    # JSON datasets (series, watchlists, alert board) for the published Corporate Credit Monitor: https://claude.ai/artifact/Qb5JB1V5NmfpKbPUySAWAr
corpcredit dashboard           # dashboards/corp_monitor.html (local self-contained copy): credit cycle, bank C&I, SLOOS, spreads, loan-fund stress, SBA, revolvers, 8-K events
```

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env            # FRED_API_KEY, SEC_USER_AGENT (read from ../situation-monitor/.env when missing)
.venv/bin/corpcredit update
.venv/bin/corpcredit sql "select * from macro_latest where series_id like 'fred:COR%'"
.venv/bin/pytest -q
```

## What is loaded today (~27.7M rows)

| source | table(s) | grain | rows |
|---|---|---|---|
| `nport` SEC N-PORT bulk (28 quarterly zips) | `loans`, `loan_observations` | corporate loan holding × quarter, ~250 loan funds / 1,544 holders, 2019-09 → 2026-07; price, IS_DEFAULT / arrears / PIK flags, LoanX-CUSIP-ISIN `loan_key` | 348k loans, 1.92M observations |
| `bdc` SEC BDC schedules of investments | `loans`, `loan_observations` | holding × quarter, 197 BDCs, 2021-09 → 2026-09 | 374k loans, 800k observations |
| `sba` SBA 7(a) + 504 FOIA tapes | `loans`, `credit_events` | loan, FY1991 → 2026, charge-off date + amount, payoff date | 1.9M loans, 1.54M events |
| `fdic` FDIC BankFind financials | `bank_quarter` | bank × quarter C&I loans / charge-offs / recoveries / past due / nonaccrual, 1984Q1 → 2026Q2 | 18.6M |
| `cdfi` CDFI Fund transaction-level reports (6 releases) | `loans`, `credit_events` | business loan, FY2015–2022, rate / term / NAICS / status snapshot | 1.59M loans, 383k events |
| `ssbci` Treasury SSBCI 1.0 + 2.0 | `loans`, `credit_events` | small-business loan 2011–2024 with `SSBCI Funds Lost` | 30k loans, 212 charge-offs |
| `mslp` Fed Main Street Lending Program | `loans`, `reference_tables` | 1,831 named mid-market loans (2020) + LLC charge-off anchors | 1.8k |
| `exim` EXIM Bank authorizations | `loans` | 53k deals FY2007+, approved / disbursed / outstanding (utilisation) | 53k |
| `etf_holdings` SRLN + FTSL daily holdings | `loans`, `loan_observations` | ~570 BSL loans per day by LoanX id; archive starts 2026-11-19 | grows daily |
| `edgar_events` EDGAR full-text search | `credit_events` | 8-K bankruptcy (Item 1.03), triggering events (2.04), forbearance, event of default per filer, 2010+ | 6.1k events (2,056 bankruptcies) |
| `edgar_revolvers` XBRL frames | `loans`, `loan_observations` | public-company revolver capacity vs drawn by quarter, 2009+ (utilisation / CCF evidence) | 6.7k company-quarters |
| `edgar_fundamentals` XBRL frames | `borrower_financials` | annual public-company debt, EBITDA proxy, interest, assets → leverage and coverage, FY2009–2025 | 129k company-years, 16k companies |
| `edgar_sic` financial statement data sets | `entities` | CIK → SIC / state for XBRL filers | 13.5k entities |
| `fred` C&I charge-offs / delinquency, SLOOS, spreads, rates, cycle drivers | `macro_series` | 38 series, 1985+ | 118k |
| `nrsro_ex1` Form NRSRO Exhibit 1 (Moody's, S&P, Fitch 2026) | `reference_tables` | 1/3/10-year transition + default matrices, 10 asset classes | 25k cells |
| `refs` published anchors (S&P 1981-2024 matrix and curves, Moody's recoveries, Basel / Lopez ρ, LEQ studies, DFAST) | `reference_tables` | hand-keyed with publisher / edition / window | 174 |

Derived views: `fund_holdings_quarterly` (stress / PIK / price trend by source), `loan_mark_dispersion` (cross-fund marks per loan), `loan_transitions`, `bank_ci_quarterly` + `ci_aggregate` (FDIC flows and rates), `sba_vintage` + `sba_chargeoffs_monthly`, `macro_latest`.

## The engine (`corpcredit simulate`)

JSON tape in (`docs/tape.schema.json`; `examples/tape_example.json` is a synthetic 74-facility direct-lending book) → loss and return distributions, per-loan ES contributions, concentration, fan charts, HTML report. Per loan: cohort PD curve by rating (S&P 1981-2024, middle-market × 1.3), monthly migration on the S&P generator, EAD = funded + CCF × undrawn + PIK accretion, mixture LGD by lien / segment with a systematic link, borrower-level prepayment with spread incentive, call protection, MTM off a rating-indexed spread curve. Dependence: one latent variable per borrower-month with market, industry and sponsor / borrower-group factors; ρ blends the Basel formula with segment anchors calibrated so a single-B book reproduces S&P's 1981-2024 annual default-rate dispersion (`tests/test_engine.py`). Scenarios: `base` (stochastic cycle), `ttc`, `current` (starts at the nowcast Z and mean-reverts), `mild` / `adverse` / `severe` / `depression` (systematic paths calibrated to 5 / 7 / 11 / 15 % speculative-grade default at the trough, DFAST-shaped), or a JSON scenario with your own `z_path`, `sofr_path`, `spread_mult`. 2,000 paths × 74 loans × 67 months runs in ~7 s.

The published **Corporate Credit Monitor** (https://claude.ai/artifact/Qb5JB1V5NmfpKbPUySAWAr, a Claude Data dashboard; private until shared) shows the alert board, credit-cycle charts, loan-fund stress, four watchlists (newly flagged loans, biggest mark-downs, recent 8-K bankruptcies, BDC holdings below 80 or non-accrual), SBA and public-company panels; every figure links to its dataset file and the SQL that produced it. `corpcredit export-dashboard` regenerates the datasets; `config/dashboard_artifact.json` maps them to the artifact's files. `corpcredit dashboard` writes a self-contained monitor page (same style as the oil monitor) with the Z nowcast, FDIC vs FRED C&I cycle, SLOOS, spreads, N-PORT / BDC stress and PIK trends, SBA charge-offs and vintage losses, public-company revolver utilisation and 8-K distress filings. `corpcredit nowcast` builds the systematic factor history (default-implied from C&I charge-offs since 1985, plus an indicator composite from SLOOS, delinquency, spreads, N-PORT stress, BDC PIK and SBA charge-off counts) and its AR(1) projection; view `systematic_factor`. `corpcredit distributions` measures default rates by characteristic (SBA by industry / size / term / age, N-PORT by price / spread / maturity, BDC by spread / PIK), the SBA seasoning curve, LGD distribution fits (beta vs mixture), the systematic factor's shape and revolver utilisation, writes them to `reference_tables` (publisher `corpcredit_fit`) and the engine reads the small-business PD, seasoning and price-implied PD floor from them. `corpcredit calibrate` runs the grounding checks on the loaded panels (SBA implied asset correlation by vintage and calendar year, an out-of-time SBA 7(a) PD model with AUC and decile lift, loss-given-charge-off by year, FDIC aggregate implied ρ).

Not yet: importance sampling for 99.9 % tails, stochastic revolver utilisation, CLO handoff to `ccflows`, cross-release CDFI status transitions, MSLP name-matching. See `docs/HANDOFF.md`.

## Read these

* `docs/design.md` — the data reality (what is and is not loan-level), schema, modeling layer (PD/EAD/LGD, copula, simulation, scenarios), grounding tests, productionization phases.
* `docs/sources.md` — verified catalogue of every source with URLs, grain, format, gotchas, dead ends.
* `docs/research/` — six research reports: leveraged loan / private credit sources; bank regulatory and loan tapes; rating agency studies; calibration parameters and open code; deeper free sources (CDFI, SSBCI, MSLP, EFTS, claims-agent dockets); paid vendor landscape with integration routes.
* `docs/HANDOFF.md` — what needs the work computer (internal grade map, desk tape SchemaMap, licensed feeds) and the public-data to-do list.
* `docs/tape.schema.json` — the JSON loan tape the simulation engine will consume.

## Layout

```
src/corpcredit/
  paths.py http.py storage.py schema.py   # same skeleton as ogdata: manifest-driven fetch, Parquet lake, DuckDB views
  sources/{fred,bdc,nport,sba,fdic,nrsro_ex1,cdfi,ssbci,mslp,exim,etf_holdings,refs}.py   # Source subclasses: fetch() + transform()
scripts/update.sh, install_launchd.sh      # daily incremental run (needed for the ETF archive)
  reference/parameters.json               # hand-keyed published anchors with publisher / edition / universe / window
  models/{tape,params,migration,scenarios,simulate,metrics,report}.py   # the engine
  models/{nowcast,calibrate,dashboard}.py   # Z nowcast, grounding checks, monitor page
data/   raw/<source>/  parquet/<table>/source=<src>/  warehouse.duckdb  manifest.json  runs.jsonl   (git-ignored)
```
