# tcred-data

The data service behind the TCRED dashboard (`../situation-monitor`). It fetches every feed, enriches
and derives what needs deriving, and writes one SQLite store the dashboard reads. The dashboard never
fetches anything itself; this project never serves pages.

```
tcred-data (this)                                  situation-monitor (dashboard)
  fetchers: FRED, markets, EDGAR/ABS, BDC, global,    reads the store; API + React UI;
  RSS + Gmail newsletters, regulatory, plugins …      desks, digest, briefings, alerts, movers
  enrichment: Claude relevance + summaries, dedup
  derived: recession probits, EBP, CFSI, …
        │ writes                                         ▲ reads (+ its own app tables)
        └──────────────► data/monitor.db  ───────────────┘   contract: handoffs.store (`tcred_store`)
  control API 127.0.0.1:8001  ◄── REFRESH buttons and refresh endpoints (data/data_service.py there)
```

## Run

```bash
../scripts/setup_all.sh tcred-data      # .venv, dependencies, handoffs (from the monorepo root)
scripts/install_launchd.sh              # always-on service: com.tcred.data (scheduler + control API)
.venv/bin/tcred-data jobs               # job ids and refresh actions
.venv/bin/tcred-data run fred           # run one job now, in this process (recorded in job_runs)
.venv/bin/tcred-data action fred_refresh
.venv/bin/tcred-data serve              # foreground, instead of launchd
```

Logs: `logs/data.log` (rotating) and `logs/data.{out,err}.log` (launchd). Keys come from this
project's optional `.env`, then `~/.config/tcred/shared.env` (FRED, SEC user agent, Anthropic, Gmail).
The dollar index and other series published on a different rhythm than their frequency carry
`release: weekly` in `data_sources.yaml`, so the dashboard's freshness check allows for it.

## Schedule

Interval jobs, so a Mac that slept just runs them late. Cadences in `config/data_sources.yaml`
(`refresh_intervals`, and `sources:` for the plugin sources).

| job | every | notes |
|---|---|---|
| `feeds` | 1 h | RSS + Gmail newsletters, then Claude (Sonnet) scores and summarises new articles: **the one job that spends tokens**; `news_feeds_minutes: 0` turns it off |
| `market` | 15 min | yfinance tickers |
| `fred` | 6 h | FRED series, then the derived indicators (probits, EBP, CFSI, …) |
| `edgar` | 4 h | new filings; ABS 424B5 / FWP parsing (Claude fallback for tables it can't read) |
| `macro_forecasts` | 1 h | ingests macrobot's tcred bundle |
| `trust_perf`, `health`, `regulatory` | 12 h | 10-D trust performance, feed health, Federal Register + agencies |
| `bdc`, `hhdc` | 24 h | SEC BDC dataset (latest file), NY Fed household debt flows |
| `sifma` | 6 h | SIFMA drop folder (below) |
| `article_dedup` | 30 min | near-duplicate story clusters |
| `backup` | 24 h | store snapshot (below) |
| plugin sources | their own | `manheim`, `cfpb`, `trace`, `sce`, `sba`, `nfib`, `corpcredit`, …: `tcred-data jobs` lists them |
| `spf`, `nyfed_sme`, `fed_mpt` | 7 d / 24 h / 24 h | street consensus (below) |
| `pcdi` | 7 d | Proskauer private credit default index (below) |
| `oaktree` | 24 h | Oaktree memos and market commentary, as street research articles (below) |
| `tbac` | 24 h | Treasury Borrowing Advisory Committee report and minutes, as street research articles (below) |
| `house_views` | 2 h | reads street research through `claude -p` and stores each piece's view as JSON (below) |
| `fed_sep` | 24 h | the Fed's own median projections, dated by release (street consensus, below) |
| `ecb_spf` | 7 d | ECB forecaster survey for the euro area (street consensus, below) |
| `boe_mps` | 24 h | Bank of England market participants survey (street consensus, below) |
| `cftc_positioning` | 24 h | CFTC futures positioning of leveraged funds and asset managers (below) |

**History.** Scheduled EDGAR jobs only look back a few weeks. `scripts/backfill_history.sh [abs|pricing|bdc]`
pulls the full history (30–90 min); each step is safe to re-run.

**SIFMA drop folder.** SIFMA's issuance workbook sits behind a sign-up form, so it can't be fetched:
download the *US ABS Issuance* xlsx monthly and drop it in `data/sifma_drops/`; the `sifma` job parses
it and moves it to `data/sifma_drops/parsed/`.

**Backups.** `backup` snapshots the store with SQLite's online backup (safe while both services run)
into `data/backups/monitor-YYYY-MM-DD.db`, keeping 14 days. `tcred-data action backup_run` takes one now.

## Street research feeds

`config/feeds.yaml` has a third feed list, `street_feeds`: published research and house views from
banks, asset managers and credit managers (Morgan Stanley's daily research podcast with full
transcripts, Goldman Sachs Exchanges, RBC Economics, Lincoln International, Loomis Sayles, Flat Rock
Global, ING Think, Guggenheim's Macro Markets podcast, Scotiabank's Perspectives podcast, CRED iQ, J.P. Morgan's Notes on the Week Ahead and Eye on the Market podcasts, Goldman Sachs's The Markets podcast, DoubleLine Minutes). The last five were added on the owner's decision for personal use: CRED iQ's terms page could not be read by the check, and J.P. Morgan's site terms restrict storing its materials, so re-read both before using this on a work machine. They ride the ordinary `feeds` job (same scoring, summaries
and de-duplication) but are stored with `source_type = 'street'`, which is what the dashboard's desks
key on to read them over days and weeks rather than the 36-hour news window. Two things differ from
other feeds: a podcast entry with no page link is identified by its audio address, and its body is
taken from the description when that is where the transcript sits. Only public syndication feeds are
listed, each checked for items, against robots.txt, and against the site's terms of use (read
2026-12-31). Left out because their terms bar automated access: Bridgewater, Churchill (whose
robots.txt also disallows its feed), Angel Oak, BlackRock, KKR and TD Economics. A second check on 2026-12-31 ruled out Apollo, Blue Owl, dv01,
Morningstar DBRS and Janus Henderson (terms bar automated access) and Ares (robots.txt). Not read, so not
ingested: Goldman Sachs Insights (the site refuses scripted requests). Before adding a house, read its
terms for a clause on robots, spiders or automated access.

**Houses with no feed** (`street_pages.py`). Oaktree publishes Howard Marks's memos and its market
commentary only as web pages; its terms allow downloading for personal, non-commercial use with the
copyright notice kept, and say nothing against automated reading. Job `oaktree` reads the insights
page once a day (the page carries the whole list), fetches each new written piece once (`meta` key
`street_pages_oaktree`), and stores it as a `street` article with its notice intact. It is kept slow
on purpose: at most six pages a run, five seconds apart, nothing older than 120 days.

Job `tbac` in the same module stores the Treasury Borrowing Advisory Committee's quarterly report
to the Secretary and its minutes: the dealers' and investors' own read of rates, demand and issuance,
given to Treasury. Treasury keeps one page listing the latest quarter's documents; both are press
releases linked from it and each is read once (`meta` key `street_pages_tbac`). The dashboard keeps
these, and Oaktree's memos, in the desks' briefing window for longer than ordinary research
(`_STREET_SLOW` in its `data/desks.py`).

**Before running this anywhere but a personal machine:** every house's terms that were read grant
use for personal, non-commercial purposes only. Running these feeds inside a firm is a different use
and needs its own check (or the firm's own research subscriptions).

**House views** (`house_views.py`, job `house_views`, every 2 h, six pieces a run). The ordinary
summary is two or three sentences, which loses most of a research transcript. This job reads each
street piece that has a body and a relevance score of 3 or more and stores, in `articles.house_view`
(JSON; `house_view_at` is when): the call in one sentence, stance, horizon, forecasts as stated,
the reasoning, what would prove it wrong, and whether the piece says it is above or below consensus.
A piece that argues nothing is stored as `{"is_view": false}` and the desks skip it.

- It calls the Claude Code command line in headless mode (`claude -p`), not the API, so it needs the
  `claude` program installed and signed in for the user the service runs as (`CLAUDE_BIN` overrides
  the path). If it is missing the job logs a warning and does nothing.
- The article text is someone else's writing, so the call runs with all tools off, no settings or
  MCP servers, from an empty directory, and only a reply that parses as the expected JSON is kept.
- `HOUSE_VIEW_MODEL` (default `sonnet`) and `HOUSE_VIEW_BATCH` (default 6) are environment settings.
  To work off a backlog at once: `HOUSE_VIEW_BATCH=50 .venv/bin/tcred-data run house_views`.

## Street consensus

`consensus.py` stores what forecasters and the market expect as ordinary series (category
`consensus`), so the dashboard's desks can set them beside macrobot's forecasts
(`situation-monitor/backend/data/consensus.py`). The sources are free; only `fed_sep` needs a key (FRED).

| job | source | series | history |
|---|---|---|---|
| `spf` | Philadelphia Fed Survey of Professional Forecasters (`medianlevel.xlsx`, `prob.xlsx`) | `SPF_<VAR>_Q0/Q1/Q4`: growth, unemployment, CPI, core PCE, bill, 10-year, Baa yield, Baa-Treasury spread, probability GDP falls | quarterly, 1968+ |
| `nyfed_sme` | New York Fed Survey of Market Expectations (one tidy xlsx per FOMC meeting) | `SME_FFR_3M/12M/LR`, `SME_UST10Y_*`, `SME_RGDP/UNEMP/COREPCE_CY/NY`, `SME_*_RECESSION_*`, each with `_P25` / `_P75` | per meeting, Jul 2023+ |
| `fed_mpt` | Atlanta Fed Market Probability Tracker (SOFR options) | `MPT_SOFR_3M/12M` mean, `_P25`, `_P75`, `_PROB_HIKE`, `_PROB_CUT` | daily, Mar 2023+ |

`fed_sep` adds the FOMC's Summary of Economic Projections medians from FRED (needs `FRED_API_KEY`):
`SEP_<FFR|RGDP|UNEMP|PCE|COREPCE>_<CY|NY|12M|LR>`. FRED dates these by the year the projection is
for; here each is dated the day it was published (the FRED vintage date) and the target is in the id
(`CY` release year, `NY` the year after, `12M` whichever year-end is nearer 12 months out, `LR`
longer run). The first run reads the last eight releases, later runs only new ones (`meta` key
`consensus_sep_vintages`).

`ecb_spf` is the euro-area counterpart: the ECB Survey of Professional Forecasters' mean forecasts
from the ECB Data Portal (dataflow `SPF`, one request), stored as
`ECBSPF_<HICP|RGDP|UNEMP>_<CY|NY|LR>` from 2000 and dated the first day of the survey quarter's
second month. The dashboard's global desk reads them.

`boe_mps` is the UK one: the Bank of England's Market Participants Survey, one workbook per MPC
meeting, giving quartiles for Bank Rate and CPI inflation one and two years ahead
(`BOEMPS_<BANKRATE|CPI>_<1Y|2Y>` with `_P25`/`_P75`, dated the first of the survey's month). The Bank
publishes no list of files, so the job tries each month's address: two years back on the first run,
then the last three months (months already read are in `meta` under `consensus_boe_files`).

Not available to a script (each refuses automated requests, so none is ingested): Fannie Mae's and
the Mortgage Bankers Association's housing forecasts, and the IMF's DataMapper API. Kalshi's prediction-market API answers without a key, but its developer agreement limits the API to a member's own trading and forbids storing the data for anything else, so the recession-odds job that briefly existed was removed.

- **A point's date is when the view was given**, not the period it is about: the SPF is dated the
  15th of the survey quarter's middle month, the NY Fed survey its response deadline, the tracker
  the trading day. The horizon is in the series id (`Q4` = four quarters ahead, `12M`, `NY` = Q4 of
  next year, `LR` = longer run).
- **Everything is in percent.** SPF growth is computed from the median GDP level path and
  annualised; the NY Fed file's fractions and the tracker's basis points are converted.
- The NY Fed job reads every file on the survey page the first time, then only new ones (the list of
  files already read is in `meta` under `consensus_sme_files`). Older surveys did not ask every
  question, so some series (10-year yield, the annual outlook questions) have gaps.

## Positioning

`positioning.py` (job `cftc_positioning`, daily; the data is weekly) reads the CFTC's Traders in
Financial Futures report from the CFTC's own public API and stores, for ten contracts (SOFR, fed
funds, 2/5/10-year and bond Treasuries, S&P 500, VIX, euro, yen), the net position of leveraged funds
and of asset managers as a percent of open interest: `POS_<MKT>_<LEV|AM>_NET_PCT`, category
`positioning`, from 2015, dated the report's Tuesday. Positive is net long. Leveraged funds' Treasury
shorts are mostly the basis trade, so the change says more than the level.

## Private credit benchmarks

`private_credit.py` (job `pcdi`, weekly) turns the Proskauer Private Credit Default Index into a
series, `PCDI_DEFAULT_RATE` (category `private_credit`, quarterly, dated the first day of the quarter
covered). Only the headline rate is public; the full report goes to the firm's clients. There is no
feed and every release has its own address, so releases are found through the site's sitemap and each
is read once (`meta` key `pcdi_pages`). The rate is taken from the release's address when it carries
one and the text states the same figure, else from the first stated "default rate of X%". Quarters
with no release page of their own are filled from the comparison a later release quotes ("from 2.51%
in Q2 2026", read only from the text before the borrower-size breakdown) and never overwrite a release. The 2020 releases carry no date and are skipped.

## BDC data

Source: SEC's BDC data sets (one zip per quarter to 2025, then monthly). Each zip has the schedule of
investments (`soi.tsv`) and the XBRL facts (`num.tsv`). `bdc.py` turns them into `bdc_holdings` and one
`bdc_summary` row per fund and quarter. Filers tag inconsistently, so several rules guard the numbers:

- **Holdings** come from the per-investment axis (identifier, then issuer name) when a fund files at
  least 5 members on it. Affiliation (unaffiliated / affiliated / controlled) qualifies a holding; it is
  not a breakdown of its own. Only the latest filing for each fund and date is used, and re-parsing
  replaces what was stored.
- **Totals.** Some filings mix subtotal rows into the holdings, so when the fund's own reported
  portfolio total (`InvestmentOwnedAtFairValue` / `AtCost`) differs from the holdings sum by more than
  10%, the reported total wins. Facts are read for comparison dates too: a December quarter usually comes
  from the next Q1 10-Q.
- **Non-accrual** is each fund's own reported figure, found under about 200 different tag names
  (fraction preferred, fair-value basis first). About a third of funds report one in machine-readable
  form; the rest are NULL (unknown), never 0%.
- **Lien mix** is shown only when at least half the holdings name their lien, as shares of the holdings
  read. **Interest rates** above 1 are treated as percents. **Mark-to-cost** uses holdings with both values.
- The dashboard's trend charts also skip a fund-quarter over 10× its own median size (wrong-scale
  filings) and quarters with fewer than 20 funds.

Known gaps: SEC's June 2026 file doesn't parse (its quarters are covered by neighbouring files); funds that
report non-accruals only in text tables aren't captured. Full re-parse: `.venv/bin/python
scripts/backfill_bdc.py` (24 files, 20–30 min).

## Layout

| path | what |
|---|---|
| `src/tcreddata/` | one module per source (`fred.py`, `bdc.py`, `global_europe.py`, …), enrichment (`classifier.py`, `summarizer.py`, `article_dedup.py`), derived series (`indicators.py`) |
| `src/tcreddata/scheduler.py` | the ingest schedule (cadences in `config/data_sources.yaml` `refresh_intervals`) |
| `src/tcreddata/sources.py` | pluggable-source registry; `publish_catalog()` writes `source_catalog` for the dashboard |
| `src/tcreddata/actions.py`, `manual_jobs.py`, `service.py` | the control API: synchronous refresh actions and background jobs |
| `src/tcreddata/store.py` | upserts and job bookkeeping on the shared store (schema: `../handoffs/src/handoffs/store.py`) |
| `plugins/` | drop-in sources (`corpcredit.py` reads corp-credit's export); guide in `plugins/README.md` |
| `config/` | `feeds.yaml`, `data_sources.yaml` (FRED series, tickers, EDGAR, cadences, publisher tiers) |
| `scripts/` | launchd install, history backfills (`backfill_history.sh`), one-off reparse/retag scripts |
| `data/` (git-ignored) | `monitor.db` + nightly `backups/`, `cache/`, `sifma_drops/`, `kbra/presales/` |

## The store contract

`handoffs.store` (monorepo root) holds the schema, the connection settings both processes use (WAL,
30 s busy wait) and who writes what: this service writes the data tables; the dashboard writes only
its app tables (digests, briefings, desk runs, watchlists, alert events) and the article triage
columns; `meta` and `job_runs` are shared, each side writing its own keys and job ids. Adding tables
or columns is free; a breaking change bumps `STORE_SCHEMA_VERSION`'s major. The dashboard's DATA
modal validates the store and shows whether this service is reachable.

## Tests

```bash
.venv/bin/python -m pytest -q
```
