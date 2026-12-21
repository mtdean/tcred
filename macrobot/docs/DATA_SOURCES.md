# DATA SOURCES

All sources are public. The FRED API key lives in the `FRED_API_KEY` environment
variable — never commit it. Raw pulls cache to `data/cache/` (git-ignored).

## FRED / ALFRED (primary hub)
- **Access:** REST API, key required. ALFRED endpoint gives real-time *vintages*.
- **Use for:** most macro series + as a convenient mirror for Treasury/BLS/BEA series.
- **Key series (illustrative):**
  - Rates: `DGS3MO`, `DGS2`, `DGS10`, `DGS30`, `T10Y2Y`, `T10Y3M`, `FEDFUNDS`, `SOFR`
  - Term premium inputs / fed funds expectations: `EFFR`
  - Activity: `GDPC1`, `INDPRO`, `PAYEMS`, `UNRATE`, `ICSA`
  - Inflation: `CPIAUCSL`, `CPILFESL`, `PCEPI`, `PCEPILFE`, `T5YIE`, `T10YIE`
  - Credit: `BAMLC0A0CM` (IG OAS), `BAMLH0A0HYM2` (HY OAS), `BAA10Y`, `DRSFRMACBS`
- **Vintage:** prefer ALFRED vintages for any backtest/real-time evaluation.

## U.S. Treasury
- **Access:** Treasury "Daily Treasury Par Yield Curve Rates" (XML/CSV, no key).
- **Use for:** authoritative daily par yields; zero curve construction inputs for the
  term-structure models. Cross-check vs. FRED `DGS*`.

## BLS (Bureau of Labor Statistics)
- **Access:** BLS Public Data API (optional registration key raises rate limits).
- **Use for:** employment (CES/CPS), CPI detail, wages (`CES0500000003`), JOLTS.

## BEA (Bureau of Economic Analysis)
- **Access:** BEA API (free key).
- **Use for:** GDP & components, PCE, national/regional accounts at source granularity.

## FRED-MD / FRED-QD (McCracken & Ng)
- **Access:** monthly/quarterly CSV vintages published by the St. Louis Fed
  (https://www.stlouisfed.org/research/economists/mccracken/fred-databases).
  `macrobot.data.fredmd.FredMdSource` reads them from
  `data/cache/fredmd/{monthly,quarterly}/YYYY-MM.csv`; `scripts/fetch_fredmd.py`
  downloads them. The site's bot protection stalls scripted downloads from the
  user's Mac (checked 2026-12-18), so save the files from a browser instead.
  A vintage for month M is treated as known from the last day of M.
- **Use for:** standardized large macro panels (≈120+ monthly series) with documented
  stationarity transforms — the natural input to dynamic-factor / nowcasting models.
- **Citation:** McCracken, M.W. & Ng, S. (2016), "FRED-MD: A Monthly Database for
  Macroeconomic Research," *Journal of Business & Economic Statistics*.

## Reference series for reproduction targets
- **ACM term premium:** NY Fed publishes daily ACM term-premium estimates (1–10y) —
  used as the reproduction benchmark for the Phase-1 term-structure model.
- **Excess Bond Premium:** Fed FEDS-notes EBP / recession-risk series — benchmark for
  the Phase-2 credit model.

## International (BIS, IMF FSI, OECD, ECB, Eurostat, UK, BoJ, crisis databases)

Seven panel sources (BIS, IMF FSI, OECD, ECB, Eurostat, UK Insolvency Service, BoJ Tankan) plus
crisis databases (JST, ESRB, Laeven-Valencia), no keys, in `src/macrobot/data/intl/`. **Full
per-source reference (endpoints, query keys, series ids, caches, cadence, gotchas, fixes):
`docs/INTERNATIONAL_SOURCES.md`**; how the pieces fit: `docs/INTERNATIONAL_ARCHITECTURE.md`.
One tidy panel: `scripts/update_intl.py` → `data/cache/intl/panel.parquet`; coverage in
`docs/international_coverage.md`; health check `scripts/check_intl_sources.py`.

## corp-credit (sibling repo, read-only)

The corporate-credit warehouse in `../corp-credit` (see `docs/STATUS.md` §9 for what it is). Not a dependency:
read it only when a model needs corporate default or private-credit data that the public macro sources lack.

| What | Where | Notes |
|---|---|---|
| Time series | `../corp-credit/data/parquet/macro_series/source=*/` (Parquet; columns include `series_id`, `period`, `value`) | `fjc_bk:business_ch11`, `fjc_bk:business_ch11_liabilities_ge_10m`, `fjc_bk:business_ch7` (monthly); `bdc_nonaccrual:all:pct_fv_reported` (quarterly); `snc:*` (annual); `warn:notices`; `dfast<year>_supervisory_<scenario>:*`; `bds:*` (Census BDS) |
| Cycle factor | `../corp-credit/data/parquet/models/systematic_factor.parquet` | quarterly `z_chargeoff_fred`, `z_blend`, `z_private`, `z_mm`, `bdc_hard_ann_pct`, `bdc_broad_ann_pct` |
| Everything else | `../corp-credit/data/warehouse.duckdb` (views over the Parquet; open `read_only=True`) | `loans`, `loan_observations`, `credit_events`, `ratings`, `bank_quarter`, `borrower_financials`, `covenants`, `entities`; column docs in its `docs/data_dictionary.md` |
| Dashboard export | `../corp-credit/data/dashboard_export/tcred_series.json` | the `CC_*` series TCRED already shows |

Refreshed by corp-credit's own daily job (02:30). The DuckDB file is locked while that job writes; read the
Parquet directly if a connection fails.

## Conventions
- Every loader returns the same `Series` / `Panel` containers (see `data/base.py`).
- Frequency alignment and transforms are centralized in `data/transforms.py`.
- Each stored forecast records the **data vintage** it was produced from.

## Consumer segmentation (age / geography / credit score / income)

**In use** — `consumer_segments` model:

| Source | Series | Cut | Access |
|---|---|---|---|
| NY Fed Household Debt and Credit report (`data/nyfed_hhdc.py`) | `HHDC_AGE_<PRODUCT>_<BAND>` flow into 90+ by age band, 2000+; `HHDC_ST_NEW90_<ST>`, `HHDC_ST_DQ90_<ST>`, `HHDC_ST_MTGDQ90_<ST>`, 2003+ | age × product; 11 states | quarterly workbook, no key |
| Philadelphia Fed Consumer Credit Explorer (`data/phil_cce.py`) | `CCE_<GEO>_<SEGMENT>_<MEASURE>`: share of borrowers severely delinquent by product (`*_DPD90`), score mix (`SUBPRIME_P`), collections (`COLLECT_P`); segments ALL, AGE_*, SCORE_PRIME / SCORE_NONPRIME, INC_LOWMOD / INC_MIDUP (2014+) | US + 50 states + DC + 386 metros (`M<cbsa>`) | public JSON per geography, 2005+, no key; score model break 2025Q2 |
| NY Fed Survey of Consumer Expectations (`data/nyfed_sce.py`) | `SCE_<TOPIC>_<SEG>`: DELINQ, JOBLOSS, UNEMP, HHINC by age / income / education / region; `SCE_CREDIT_HARDER_ALL`, `SCE_FIN_WORSE_ALL` | monthly, 2013-06+ | chart-data workbook, no key |
| FRED release 447 (Philadelphia Fed FR Y-14M large-bank card and mortgage data) | `RCCCBBALDPD30P`, `RCCCBSHRMIN`, `RCCCBACTIVEUTILPCT90`, `RCCCBSCOREPCT10`, `RCCCBPCTCLDEC`, `RCCCOACTPCTSCORELT660`, `RCCCBNCOPCT` | national, quarterly 2012Q3+; no delinquency by score band | API |
| FRED | `<ST>UR` state unemployment, `<ST>STHPI` FHFA state home prices | state drivers (all 51) | API |

**Candidates, surveyed 2026-11-18 (web search; download formats not yet tested unless noted):**

| Source | What it adds | Cut | Role |
|---|---|---|---|
| CFPB Consumer Credit Trends (CSV per chart; github.com/cfpb/consumer-credit-trends-data) | Origination volumes for mortgage, card, auto, student by score band, neighbourhood income, age | score, income, age | explanatory (credit supply / mix) |
| CFPB Mortgage Performance Trends / FHFA NMDB aggregate statistics | 30-89 and 90+ day mortgage delinquency, monthly from 2008 | state, metro, county | target (mortgage, all states) |
| Urban Institute Debt in America | Share with debt in collections, delinquency by product, median score | county; annual | cross-section target |
| Opportunity Insights credit access data | Credit score and delinquency by county | county | cross-section |
| SEC Form ABS-EE (EDGAR) | Loan-level auto ABS tapes: score, state, income, LTV, term, monthly performance; 2017+ | loan level | target (auto, all cuts) |
| Fannie Mae / Freddie Mac loan-level performance files | Score × LTV × DTI × state × vintage, monthly performance | loan level; registration required | target (mortgage) |
| LendingClub historical loan files (through 2020; no longer published) | Unsecured personal loans with score, income, DTI, state, outcome | loan level | target (personal loans; dated) |
| HMDA | Mortgage originations with borrower income and tract | loan level; annual | explanatory |
| BLS / FRED | Unemployment by age band (`LNS14000036`, `LNS14000089`, …), county unemployment (LAUS), county wages (QCEW) | age, county | explanatory |
| Atlanta Fed Wage Growth Tracker | Wage growth by age and wage quartile | age, income | explanatory |
| Fed Distributional Financial Accounts | Assets and liabilities by income and wealth percentile, quarterly | income | explanatory (buffers) |
| US Courts bankruptcy filings (F-2 / F-5A tables) | Chapter 7 and 13 filings | district, county; quarterly | target |
| Dept. of Education FSA Data Center | Federal student portfolio by status, age and state | age, state | target (student) |
| EIA state gasoline prices; Zillow rents (ZORI) | Cost-of-living pressure | state, metro | explanatory |
