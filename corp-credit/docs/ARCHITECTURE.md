# corp-credit architecture: how the data sources fit together

> **Read this first** when taking over corp-credit, for example as the agent on the work computer.
> Then:
> * `docs/source_reference.md`: generated daily. One card per source: endpoints, keys, tables,
>   rows, raw archive, last run, and the module docstring with that source's quirks.
> * `docs/sources.md`: narrative catalogue, with history, results, dead ends and paid
>   alternatives.
> * `docs/data_dictionary.md`: generated. Every field of every table by source.
> * `docs/design.md`: data reality and the loss engine.
> * `docs/HANDOFF.md`: open items and decisions.
> * `docs/WORK_COMPUTER.md`: moving machines.

## 1. What it is

A public-data warehouse of US corporate credit plus a loan-level Monte Carlo loss engine for the
desk's loan books.

- **The warehouse:** 29 registered sources, about 30 million rows. It covers four segments:
  - broadly syndicated loans (BSL);
  - middle market / private credit;
  - bank C&I;
  - small business.
  It also holds the reference tables used to calibrate the engine.
- **The engine:** takes a loan tape and produces loss distributions under the Fed DFAST-calibrated
  scenarios (`docs/design.md`).

## 2. Data flow

```
 PUBLISHERS                         SOURCE MODULES src/corpcredit/sources/<name>.py   (registry.py lists them)
 SEC (BDC, N-PORT, EDGAR FTS/XBRL/   ── fetch() ──► data/raw/<name>/   raw files, ETag / sha256 manifest (data/manifest.json)
 financial statement data sets),                    │      some archives are irreplaceable (etf_holdings, courtlistener_cases)
 FDIC, FRED, Fed (DFAST, MSLP, SNC),               │
 SBA, CDFI, Treasury, EXIM, Census,  ── transform() ─► data/parquet/<table>/source=<name>/<partition>.parquet
 FJC, CourtListener, CT, Big Local                  │      canonical tables (schema.py): loans, loan_observations,
 News (WARN), ETF issuers, NRSROs                   │      credit_events, ratings, bank_quarter, reference_tables,
                                                    │      entities, borrower_financials, covenants, macro_series
                                                    ▼
                         storage.build_views() ─► data/warehouse.duckdb   one view per table (union over sources)
                                                    │      + derived views (macro_latest, loan_latest, rating_latest, …)
                                                    │      + one view per data/parquet/models/*.parquet (entity_xref, systematic_factor)
                                                    ▼
   MODELS src/corpcredit/models/   nowcast (systematic factor Z: bank blend z_blend, private-credit z_private, z_mm)
                                   params / simulate / metrics / report / onepager   (the loss engine)
                                   entity / lookup / watchlist / comps / pik / backtest / priors / calibrate / covenants / ccf
                                                    │
         ┌──────────────────────────────────────────┼──────────────────────────────────────────┐
         ▼                                          ▼                                          ▼
 data/parquet/models/*.json|parquet       data/dashboard_export/*.json                 docs/*.md (generated)
 (pik_study, backtest_bdc, …)             tcred_series.json → situation-monitor        data_dictionary, source_reference,
                                          tcred-data/plugins/corpcredit.py (CC_*);           backtest, priors_evidence
                                          watchlist.json (desk names, confidential)
```

## 3. Sources by segment

The full cards are in `docs/source_reference.md`.

| Segment | Sources | What they give the engine |
|---|---|---|
| BSL | `nport`, `etf_holdings` | loan-level marks, default / PIK flags, LoanX ids across ~250 loan funds; daily ETF holdings |
| Middle market / private credit | `bdc`, `fjc_bankruptcy`, `courtlistener_bk`, `courtlistener_cases`, `mslp`, `warn` | BDC schedules of investments (marks, PIK, non-accrual), bankruptcy filings and outcomes, the Main Street Lending tape, layoffs |
| Large corporate (public filers) | `edgar_debt`, `edgar_revolvers`, `edgar_fundamentals`, `edgar_events`, `edgar_plans`, `edgar_petition`, `edgar_covenants`, `exim` | facility-level debt, revolver utilisation (CCF), leverage / coverage, defaults and plan recoveries (LGD), covenants |
| Bank C&I | `fdic`, `fred`, `dfast`, `snc` | charge-offs and non-accruals by bank, SLOOS, spreads, stress-test loss rates, SNC classified shares |
| Small business | `sba`, `cdfi`, `ssbci`, `census_bds`, `ct_ucc` | loan tapes with charge-offs (SBA 7(a) / 504, CDFI, SSBCI), firm death rates, liens |
| Reference | `refs`, `nrsro_ex1`, `rating_history`, `edgar_sic` | published PD / LGD / correlation anchors, agency transition matrices, Egan-Jones rating histories, SIC codes |

## 4. What runs when

**LaunchAgent `com.corpcredit.update`, daily at 02:30.** It runs `scripts/update.sh`, which logs to
`logs/update-<timestamp>-<mode>.log`:

1. **Updates.**
   - Daily mode runs the `DAILY` list: `etf_holdings fred edgar_events warn courtlistener_cases`.
     These sources must be captured every day or are cheap.
   - On the 5th of each month, or with `scripts/update.sh all`, every active source runs.
     N-PORT is the long pole, taking hours.
2. `build-db` rebuilds the DuckDB views.
3. `export-dashboard` and `export-tcred` write the dashboard JSON and the TCRED plugin input.
4. `data-dictionary` and `source-reference` regenerate their docs.
5. `entities`, `watchlist` (only if `data/watchlist.csv` exists), `pik`, `backtest`, `priors` and
   `macro-scenarios` run. `macro-scenarios` reads macrobot's scenario file and is skipped if the
   file is absent.
6. `status` prints row counts per table and source.

Each post-update step is non-blocking. A failure is logged as `<step> failed` and the rest
continue.

## 5. Conventions

- **Source contract** (`sources/base.py`):
  - A `Source` subclass sets its metadata: `name`, `title`, `segment`, `url`, `tables`,
    `cadence`, `granularity`, `history`, `loan_level`, `requires_key`, `status`, `notes`.
  - It implements `fetch(ctx)`, which returns the raw files that changed, and `transform(ctx,
    changed)`, which yields `(table, partition, DataFrame)`.
  - `Source.run()` orchestrates both and appends a record to `data/runs.jsonl`.
  - **The module docstring is the documentation:** what the data is, the URLs, the parsing and
    the caveats. `tests/test_source_reference.py` fails if it is missing.
- **Incremental by default.** A source whose raw files did not change is "unchanged" and is not
  rebuilt. `corpcredit update <name> --force` re-fetches and rebuilds; `--transform-only`
  rebuilds from raw.
- **Canonical schema:** `schema.py` defines every table and its columns. Source-specific extras
  go in the `extra` JSON column; `docs/data_dictionary.md` lists them per source.
- **Identifiers.**
  - `loan_id` and `borrower_key` are built per source.
  - Cross-source entity resolution is `corpcredit entities` → `entity_xref`, keyed `cik:…` or
    `nm:…`. It normalises names and strips PE holding-company words when at least two distinctive
    words remain.
  - The BDC `loan_id` hashes the identifier text, which changes when the rate changes. Use the
    position key in `models/pik.panel` across quarters.
- **Keys and secrets.**
  - Keys are read from `.env` first, then from the sibling `~/.config/tcred/shared.env`
    (`paths.load_shared_dotenv`). Only `KNOWN_KEYS` are imported: `FRED_API_KEY`,
    `SEC_USER_AGENT` / `EDGAR_USER_AGENT`, `COURTLISTENER_TOKEN` and `CORPCREDIT_DATA`.
  - **On the work computer, put them in corp-credit's own `.env`.**
  - Logs and `runs.jsonl` redact credentials in URLs (`paths.redact`).
  - git-secrets runs on commit, so build credential-like strings from pieces in code.

## 6. Cross-source gotchas

These are operational. The source-specific quirks are in each card's docstring.

| Gotcha | Where | What to do |
|---|---|---|
| The SEC requires a descriptive User-Agent with a contact e-mail; EDGAR allows 10 requests / s | all `edgar_*`, `bdc`, `nport` (`http.py`) | set `SEC_USER_AGENT` in `.env`; a 403 from sec.gov almost always means the agent string |
| CourtListener budget is per account: 5 / min, 50 / h, 125 / day | `courtlistener_cases` (`courtlistener.py`, `data/courtlistener_budget.json` + `.lock`) | run it on **one** machine only; the client caps at 110 / day |
| Irreplaceable raw archives | `etf_holdings` (issuers publish only today's file), `courtlistener_cases` (weeks of budget) | back up `data/raw/` before moving (`scripts/snapshot.sh`); restore before the first update |
| launchd starts shells with a 256 open-file limit; DuckDB opens every parquet behind a view | `paths.raise_fd_limit`, `ulimit -n` in update.sh | already handled; if "Too many open files" appears, check the limit |
| `warehouse.duckdb` is locked while a writer runs | `build-db`, model commands | read-only connections (`storage.connect(read_only=True)`); avoid running `build-db` during an update |
| The FRED CSV endpoint is bot-blocked from many hosts; ICE BofA OAS series keep only ~3 years | `fred` | the JSON API with `FRED_API_KEY`; use BAA10Y / AAA10Y for long spread history |
| Schedule-heading rows ("Total Software", "First lien debt") in BDC schedules | `bdc`, models | excluded with `models/entity.JUNK_BORROWER_SQL` (full pattern with `(?i)` in DuckDB) |
| N-PORT quarterly zips are large (~12 GB raw) | `nport` | the monthly full run; a core snapshot leaves N-PORT to re-download |
| Corporate networks block hosts | all | `corpcredit doctor` checks 18 hosts; set `HTTPS_PROXY` / `REQUESTS_CA_BUNDLE` |

## 7. How to …

**Check health:**
- `corpcredit doctor` (add `--offline` to skip the network): packages, keys, proxy, hosts,
  tables, irreplaceable archives, freshness, launchd, TCRED export.
- `corpcredit status`: rows per table and source.
- `docs/source_reference.md`: last run per source.

**Re-run one source:** `corpcredit update <name>` (add `--force` to re-fetch everything), then
`corpcredit build-db`.

**Add a source**
1. Create `sources/<name>.py` with a `@register`ed `Source` subclass. Fill in all metadata, and
   write a module docstring covering what the data is, the endpoints, the parsing and the caveats.
2. Implement `fetch()` (put raw files under `self.raw`, return the files that changed) and
   `transform()` (yield canonical-table frames).
3. Add the import to `registry._load()`, and to `DAILY` in `scripts/update.sh` if it must run
   daily.
4. Add a fixture-based test.
5. Run `corpcredit update <name>`, `corpcredit build-db`, `corpcredit data-dictionary` and
   `corpcredit source-reference`.
6. Add a narrative entry in `docs/sources.md` with results and dead ends.

**Debug a failing source**
1. Find its last record: `grep '"source": "<name>"' data/runs.jsonl | tail -3`, plus the error
   in the latest `logs/update-*.log`.
2. Read the card's docstring for its known quirks.
3. Re-run with `-v`: `corpcredit -v update <name>`.
4. If the publisher changed format, `--transform-only` re-parses the raw files once the parser is
   fixed.

## 8. Decision log (source and data choices; engine decisions are in design.md and HANDOFF)

| Decision | Reason |
|---|---|
| Public data only; Moody's / S&P / Fitch / KBRA logins skipped (2026-12-18) | user decision; NRSRO Exhibit 1, Egan-Jones 17g-7 and published anchors stand in |
| BDC and N-PORT marks as the private / BSL loan panels | the only free loan-level marks; flags (non-accrual, PIK) are a lower bound |
| Two middle-market default definitions (hard / broad) | good vs bad PIK cannot always be told apart (bad PIK = PIK marked < 90) |
| Dashboards go to TCRED, not a separate site (2026-12-18) | one dashboard; corp-credit exports `tcred_series.json` |
| Severe scenario calibrated to the Fed DFAST trough (Z = −2.79); revolver CCF 38 % | user decisions 2026-12-18 |
| International credit cycles live in `macro-research`, not here (2026-12-20) | corp-credit moves to the work computer; macrobot stays on the user's Mac |

## 9. Related repositories

`docs/HANDOFF.md` has the full "Related repositories" table.

- **situation-monitor (TCRED):** the dashboard. It reads `data/dashboard_export/tcred_series.json`
  via `tcred-data/plugins/corpcredit.py` (set `CORPCREDIT_EXPORT` if the repos are not siblings).
- **macro-research (macrobot):** macro and international credit-cycle work. It never imports
  corp-credit, and corp-credit never imports it.
  - **One file flows in (2026-12-20):** macrobot's `scenario_paths_for_corpcredit.json`, which
    holds macro scenario paths. `corpcredit macro-scenarios` turns it into Z-path scenario files
    in `data/scenarios/` (`models/macro_scenarios.py`).
  - **On the work computer,** copy the file and set `MACROBOT_SCENARIOS`.
