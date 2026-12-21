# corp-credit — corporate loan credit performance data + loan-level portfolio Monte Carlo

Sibling of `../oil-and-gas` for the corporate side of the ABF book: middle-market / direct-lending loans, broadly syndicated
loans, bank C&I and small-business lending. Pulls the public sources of corporate credit performance into a Parquet + DuckDB
warehouse (32 sources, ~31M rows, 0.7 GB) and runs grounded Monte Carlo on PD / EAD / LGD / migration / prepayment per loan. Built on a
personal machine against public data; `docs/HANDOFF.md` is the to-do list for the work computer.

```
corpcredit list                 # sources, status, cadence, history
corpcredit update [src ...]     # fetch + transform (incremental); --force rebuilds, --transform-only re-parses raw files
corpcredit status               # rows per table / source
corpcredit sql "select ..."     # query the warehouse (views over data/parquet)
corpcredit data-dictionary      # regenerate docs/data_dictionary.md (fields, fill rates, codes, extra keys per source)
corpcredit lookup "Acme Widgets"  # one borrower across every source: holder marks (BDC / N-PORT), events, covenants, ratings
corpcredit watchlist            # desk names in data/watchlist.csv -> alerts (bankruptcy, non-accrual, mark drops, new PIK, WARN, liens)
corpcredit comps --sector software --lien first --spread 550   # comparable BDC loans: spreads, marks, PIK / non-accrual, realised 8q non-accrual
corpcredit entities             # rebuild entity_xref (one entity_id per borrower across sources; lookup / watchlist use it)
corpcredit pik                  # good vs bad PIK on BDC positions: hard / broad default rates, split used by the engine
corpcredit backtest             # engine PD vs realised 4-quarter default on BDC positions -> docs/backtest.md
corpcredit priors               # engine priors (LGD by lien, cov-lite, MM PD, SB industry shape) vs public evidence -> docs/priors_evidence.md
corpcredit tape check my_tape.csv --map config/tape_map.template.json   # before a run: PD source per loan, defaults applied, problems, public marks
corpcredit simulate --tape examples/tape_example.json --scenario severe --sims 5000 --json out.json --html out.html
corpcredit onepager --tape tape.json --html onepager.html   # committee page: base / ttc / adverse / severe / severe all-hard, ES contributors, data quality
corpcredit nowcast              # systematic credit factor Z_t (default-implied 1985+ and indicator composite); enables --scenario current
corpcredit calibrate            # grounding checks: SBA rho / PD model, severity, PIT backtest, engine vs Fed DFAST portfolios
corpcredit distributions --html reports/distributions.html   # PD by characteristic, LGD fits, factor shape, EAD / CCF, plan recoveries, covenants
corpcredit mslp-match           # Main Street Lending Program borrowers -> bankruptcy filings (default labels)
corpcredit doctor               # readiness: packages, keys (never printed), proxy, network to every source host, data, archives, schedule
corpcredit export-tcred         # series for the situation monitor (TCRED) plugin
corpcredit export-dashboard | dashboard   # older JSON datasets / self-contained HTML monitor
```

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env            # FRED_API_KEY, SEC_USER_AGENT (falls back to ~/.config/tcred/shared.env), COURTLISTENER_TOKEN
.venv/bin/corpcredit update
.venv/bin/pytest -q
zsh scripts/install_launchd.sh  # daily 02:30 job (ETF / CLO archive, FRED, 8-K events, WARN, CourtListener cases; all sources on the 5th)
```

## What is loaded

**`docs/data_dictionary.md`** (generated) lists every table × source with row counts, date ranges, column fill rates, codes and
`extra` JSON keys. **`docs/sources.md`** is the acquisition reference (URLs, gotchas, caveats, results) for each source. In brief:

| area | sources |
|---|---|
| Loan-level marks & status | `nport` (loan funds, 1.9M loan-quarters), `bdc` (BDC schedules, 800k; non-accruals from XBRL footnotes), `etf_holdings` (SRLN / FTSL loans, JAAA CLO tranches, daily) |
| Government loan tapes | `sba` (1.9M loans, charge-offs), `cdfi`, `ssbci`, `mslp` (2020 mid-market cohort), `exim` |
| Public-company debt & events | `edgar_debt` (253k facilities: revolver capacity / drawn, margins), `edgar_revolvers`, `edgar_fundamentals`, `edgar_sic`, `edgar_events` (8-K bankruptcy / default), `edgar_covenants` (9.9k maintenance covenants), `edgar_plans` (ch 11 plan recoveries), `edgar_petition` (petition-date revolver balances) |
| Bankruptcy courts | `courtlistener_bk` (184k business filings, all courts), `fjc_bankruptcy` (234k cases: chapter, size, disposition), `courtlistener_cases` (private case outcomes via API, budgeted) |
| Ratings & reference | `refs` (S&P / Moody's / Basel anchors), `nrsro_ex1` (agency 1/3/10-year matrices), `rating_history` (Egan-Jones 17g-7 actions), `dfast` (Fed stress test results, scenarios, modeled loss rates, hypothetical portfolios) |
| Aggregates & signals | `fred` (C&I, SLOOS, spreads, Z.1 holders), `fdic` (bank × quarter, 1984+), `snc` (Shared National Credit 1989+), `census_bds` (firm death rates), `ct_ucc` (CT liens), `warn` (WARN notices) |

Derived views: `fund_holdings_quarterly`, `loan_mark_dispersion`, `loan_transitions`, `bank_ci_quarterly`, `ci_aggregate`, `sba_vintage`,
`sba_chargeoffs_monthly`, `macro_latest`, `systematic_factor`. Model outputs in `data/parquet/models/` (distributions, calibration, mslp_match).

## Borrower lookup and watchlist

`entity_xref` maps every borrower name in every source (BDC, N-PORT, ETF, EDGAR debt / covenants / events / plans / petitions, all
bankruptcy courts, WARN, CT UCC, MSLP, EXIM, Egan-Jones) to one `entity_id` — the CIK when any source has it, else the normalised name
(legal and foreign suffixes, tranche tags, facility text and PE holding-company words removed; exact matching only, so false merges
stay rare; ~17k entities appear in 2+ sources). `corpcredit lookup` shows who holds a name and where each holder marks it, PIK and
non-accrual by holder, the mark path, and every event; `corpcredit watchlist` runs the same checks daily on the desk's names
(`data/watchlist.csv`, kept out of git; format in `examples/watchlist_example.csv`; pin `entity_id`s copied from `lookup`).
`corpcredit comps` prices a deal against current BDC loans in the same sector / lien / facility / size band (spread percentiles, marks,
PIK and non-accrual shares, closest borrowers) and shows the realised 8-quarter non-accrual rate by spread tercile.

## The engine (`corpcredit simulate`)

JSON tape in (`docs/tape.schema.json`; `examples/tape_example.json` is a synthetic 74-facility direct-lending book) → loss and return
distributions, per-loan ES contributions, concentration, fan charts, HTML report. Per loan: cohort PD curve by rating (S&P 1981–2024,
middle-market × 1.3), monthly migration, EAD = funded + CCF × undrawn + PIK (revolver CCF **38 %**, desk decision 2026-12-18), mixture
LGD by lien / segment with a systematic link, prepayment with spread incentive, call protection, MTM off a rating-indexed spread curve.
Two default definitions for middle market: the PD anchor is broad (hard + bad PIK); each default is hard (full LGD) with p 0.55 or soft
(bad PIK that never turns hard, LGD × 0.38), and the output reports both rates (`corpcredit pik`; `--all-defaults-hard` turns the split off).
Dependence: one latent variable per borrower-month with market, industry and sponsor factors; ρ calibrated so a single-B book
reproduces S&P's default-rate dispersion.

Scenarios: `base` (stochastic cycle), `ttc`, `current` (from the nowcast), `current_mm` (nowcast incl. the BDC private-credit reading), `mild` / `adverse` (5 / 7 % SG default at the trough),
`severe_agency` (11 %, the agency-history peak), **`severe` — calibrated to the Fed's supervisory severely adverse loss rates** on its
hypothetical corporate portfolios (trough z = −2.79, ~22 % SG default; engine 2.4 / 4.9 / 8.5 % vs Fed 2.1 / 5.8 / 8.5 % over 9 quarters;
re-fit with `calibrate.calibrate_severe_to_dfast`), `depression` (0.5 sd beyond severe), or a JSON scenario (`z_path`, `sofr_path`, `spread_mult`).

## Dashboards

Charts live in the situation monitor (TCRED, `../situation-monitor`): `corpcredit export-tcred` writes
`data/dashboard_export/tcred_series.json` and TCRED's data service (`tcred-data/plugins/corpcredit.py`) turns it into Macro-tab panels (BDC non-accruals, business
bankruptcies, WARN, SNC, Z.1 holders, private-credit default rate (implied by reported non-accruals, with the coverage-biased flag-based rate alongside), credit-cycle factor incl. `z_private` and `z_mm`, cov-lite
share), shown under "Custom Sources" at the bottom of Macro. Seven series also feed TCRED's scorecards (`backend/data/scorecard.py`): BDC
non-accruals, ch 11 ≥ $10M filings, the cycle factor, the BDC hard default rate and the middle-market factor in Leveraged; business ch 7
filings and WARN notices in SMB. Add series in `src/corpcredit/models/tcred_export.py`.

The macro research bot (`../macrobot`, package `macrobot`) knows this repo exists (its `docs/STATUS.md` §9, `docs/DATA_SOURCES.md`):
it may read corp-credit's Parquet / DuckDB read-only and never imports it. One file flows from macrobot into corp-credit: macro scenario
paths (`corpcredit macro-scenarios` → `data/scenarios/`). macrobot
also holds the international (non-US) corporate + household credit-cycle work — see "Related repositories" in `docs/HANDOFF.md`.

## Read these

* `docs/ARCHITECTURE.md` — **start here when taking over**: data flow, sources by segment, schedule, conventions, cross-source gotchas, how to add / debug a source, decision log.
* `docs/source_reference.md` — generated daily: one card per source (endpoints, key, tables, rows, raw archive, last run, schedule, docstring).
* `docs/WORK_COMPUTER.md` — moving to the work computer: snapshot (`scripts/snapshot.sh`), keys, restore, `corpcredit doctor`, first tape.
* `docs/HANDOFF.md` — work queue, decisions taken, what needs the desk (tape, grade map, licensed feeds).
* `docs/data_dictionary.md` — generated field reference for every table and source.
* `docs/backtest.md` — generated: engine PD vs realised default on BDC positions, by year (TTC / PIT) and by mark × PIK.
* `docs/priors_evidence.md` — generated: each engine prior next to what the public data imply, with n and a verdict.
* `docs/sources.md` — every source: URLs, grain, format, gotchas, results, dead ends.
* `docs/design.md` — data reality, schema, modeling layer, grounding tests.
* `docs/research/` — six research reports (leveraged loans / private credit, bank regulatory, rating agencies, calibration parameters, deeper free sources, vendors).
* `docs/tape_fields.md` — every tape field, and what the engine assumes when it is blank; fill-in template `examples/tape_template.csv`
  (identity map `config/tape_map.template.json`).
* `docs/tape.schema.json` — the loan tape the engine consumes.

## Layout

```
src/corpcredit/
  paths.py http.py storage.py schema.py registry.py cli.py   # manifest-driven fetch, Parquet lake, DuckDB views, canonical schema
  courtlistener.py datadict.py doctor.py source_reference.py           # budgeted CourtListener client; data dictionary + source reference generators
  sources/*.py                                               # one Source per data set: fetch() + transform() (docstring = what it is)
  reference/parameters.json                                  # hand-keyed published anchors
  models/{tape,params,migration,scenarios,simulate,metrics,report}.py      # the engine
  models/{tape_import,tape_check,onepager,nowcast,calibrate,distributions,dist_report,ccf,covenants,mslp_match,entity,lookup,comps,pik,priors,backtest,tcred_export,dashboard,dashboard_export}.py
scripts/update.sh install_launchd.sh com.corpcredit.update.plist         # daily job
data/  raw/<source>/  parquet/<table>/source=<src>/  warehouse.duckdb  manifest.json  runs.jsonl   (git-ignored)
```
