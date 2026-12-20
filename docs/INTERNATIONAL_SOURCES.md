# International credit-cycle data: source reference

> **Who this is for:** whoever maintains the international credit-cycle work next, human or agent.
> Read `docs/INTERNATIONAL_ARCHITECTURE.md` first for how the pieces fit together.
>
> **What this file covers:** every external source — what it is, how it is fetched, what it
> produces, where it is cached, how often it changes, what went wrong while building it, and how
> to fix it. The authoritative definition of each series is the docstring of its loader module in
> `src/macrobot/data/intl/`.
>
> **Last verified:** 2026-12-20, by running `python scripts/check_intl_sources.py`.

## At a glance

| Loader (`name`) | Module | Publisher | Access | Key? | Cadence | Cache (`data/cache/intl/<name>/`) | Coverage (2026-12-20) |
|---|---|---|---|---|---|---|---|
| `bis` | `bis.py` | Bank for International Settlements | bulk CSV-in-zip | no | quarterly releases | `WS_TC_csv_flat.zip`, `WS_DSR_…`, `WS_CREDIT_GAP_…`, `WS_SPP_…` | 125,820 obs, 766 series, 65 economies, to 2026Q2 |
| `imf_fsi` | `imf_fsi.py` | IMF Financial Soundness Indicators | SDMX 3.0 JSON | no (needs a User-Agent) | quarterly | `FSIC_<indicator>.json` (14 files) | 52,509 obs, 153 countries, to 2026Q3 |
| `oecd` | `oecd.py` | OECD Data Explorer | SDMX REST CSV | no | monthly / quarterly | `bankruptcies.csv`, `unemployment.csv`, `cli.csv` | 24,799 obs, 47 areas, to 2026-11 |
| `ecb` | `ecb.py` | ECB Data Portal | SDMX REST CSV | no | quarterly | `sup_npl.csv`, `bls_std.csv` | 7,858 obs, 22 areas, to 2026Q4 |
| `eurostat` | `eurostat.py` | Eurostat | JSON-stat 2.0 | no | quarterly | `sts_rb_q.json` | 2,741 obs, 36 areas, to 2026Q3 |
| `uk_insolvency` | `national.py` | UK Insolvency Service | CSV via gov.uk content API | no | monthly | `company_long_run.csv`, `individual_long_run.csv` | 4 series, 2000-01 to 2026-11 |
| `boj` | `national.py` | Bank of Japan (Tankan) | JSON API | no | quarterly | `tankan_lending.json` | 1 series, 1990Q1-2026Q4 |
| `jst` | `crises.py` | Jordà-Schularick-Taylor Macrohistory | xlsx download | no | irregular releases (R6 now) | `JSTdatasetR6.xlsx` | 18 economies, 1870-2020 |
| `esrb_crises` | `crises.py` | ESRB European financial crises database | xlsx download | no | irregular (2022-01-20 release) | `esrb_fcdb.xlsx` | 77 events, EU + NO |
| Laeven-Valencia | `crises.py` (`laeven_valencia()`) | IMF working paper data | **saved by hand** | — | per paper edition (2026 now) | `data/manual/laeven_valencia_2026.xlsx` (git-ignored) | 164 crises, 120 countries, 1976-2023 starts |

**No credentials are needed for any international source.** FRED and EDGAR keys in `.env` belong
to other macrobot sources.

**Refresh mechanism.**
- Each loader caches its raw download and re-fetches only when the file is older than
  `cache_ttl_hours`, which defaults to 168 hours (7 days) in `IntlSource`.
- If a refresh fails, the cached copy is served, and the loader raises only when no cache exists.
- The daily job (`scripts/daily_refresh.sh`) runs `scripts/update_intl.py --modeling`, so stale
  caches roll over weekly.
- To force a re-download, run `python scripts/update_intl.py --force --modeling`.

**Common output format.** Every loader returns the same tidy frame (`data/intl/base.py`):

```
series_id   country   sector   concept   unit   period   value   source
```

- `country`: ISO 3166 alpha-2; `XM` = euro area.
- `sector`: one of `HH`, `NFC`, `PNFS`, `BANKS`, `ECON`, `ALL`.
- `period`: the period-end date.
- Mapping from ISO3 and source-specific codes: `data/intl/countries.py`. This table was generated
  from the World Bank country API; Taiwan was added by hand.

---

## 1. BIS — total credit, debt service ratios, credit gaps, property prices (`bis.py`)

- **What it is:** the BIS publishes each statistics dataset as a single flat CSV inside a zip. Each
  file holds the full history for all countries.
- **Endpoint:** `https://data.bis.org/static/bulk/<DATASET>_csv_flat.zip`.

| Dataset | Kept | Series ids | Notes |
|---|---|---|---|
| `WS_TC` total credit | borrowers H, N, P; lenders A (all) and B (banks, P only); valuation M (market); adjustment A (break-adjusted); units 770 (% GDP) and XDC | `BIS_CREDIT_GDP_{HH,NFC,PNFS}_<CC>`, `BIS_CREDIT_XDC_…`, `BIS_BANKCREDIT_GDP_PNFS_<CC>` | 48 economies |
| `WS_DSR` debt service ratios | all | `BIS_DSR_{HH,NFC,PNFS}_<CC>` | 32 economies; household / corporate split for 17 only |
| `WS_CREDIT_GAP` | ratio, trend, gap | `BIS_CREDIT_{RATIO,TREND,GAP}_PNFS_<CC>` | One-sided HP filter, λ = 400,000 (the Basel III countercyclical-buffer guide) |
| `WS_SPP` property prices | nominal and real index (2010 = 100) and y/y | `BIS_HPI_{REAL,NOMINAL}[_YOY]_<CC>` | 61 economies |

**Gotchas**
- **Column names:** CSV columns are `CODE:Label` (for example `TC_BORROWERS:Borrowing sector`),
  and values are `CODE: Label` strings. `read_flat` strips both to the code.
- **Aggregates:** BIS aggregate codes are kept as-is: `XM` euro area, `5R` advanced, `4T`
  emerging, `G2` G20, `5A` all, `XW` world. The models drop them; they are not countries.
- **Parse time:** about 14 s for all four files, almost all of it in `WS_TC`.
- **Empty selections:** an empty selection produced an object-dtype column that broke string
  concatenation. `parse_tc` now skips empty selections; keep that guard.
- **Publication lag:** roughly two quarters. Credit for quarter Q appears about two quarters
  after Q ends.

**If it breaks**
- **Download refused or non-zip:** check the URL in a browser. The BIS has moved its bulk path
  before (from `stats.bis.org` to `data.bis.org`).
- **Changed column codes:** run `read_flat()` on the zip and compare the codes against the
  filters in `parse_tc`.

## 2. IMF Financial Soundness Indicators (`imf_fsi.py`)

- **What it is:** bank asset quality (NPL ratio, provisions), real-estate exposures, and household
  and corporate balance sheets, for about 150 countries.
- **Endpoint:** SDMX 3.0,
  `https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/FSIC/+/*.{SECTOR}.{INDICATOR}.Q?c[TIME_PERIOD]=ge:2000`.
- **Format:** SDMX-JSON 2.0.

| Indicator | Sector | Series id | Concept |
|---|---|---|---|
| AQ12_CFSI_PT | S12CFSI | `IMF_NPL_RATIO_<CC>` | npl_ratio (BANKS) — 153 countries |
| AQ14_CFSI_PT | S12CFSI | `IMF_NPL_COVERAGE_<CC>` | provisions / NPL |
| FSI17_CFSI_PT | S12CFSI | `IMF_NPL_NET_CAP_<CC>` | NPL net of provisions / capital |
| FSI524_CFSI_PT, FSI520_AFSI_PT | REM | `IMF_RRE_LOAN_SHARE_`, `IMF_CRE_LOAN_SHARE_` | real-estate exposure |
| FSI526_AFSI_PT, FSI522_AFSI_PT | REM | `IMF_RRE_PRICE_YOY_`, `IMF_CRE_PRICE_YOY_` | property prices y/y |
| FSI157 / FSI179 / FSI85 _AFSI_PT | S14 | `IMF_HH_DEBT_INC_`, `IMF_HH_DEBT_GDP_`, `IMF_HH_DSR_` | household balance sheet (19-47 countries) |
| FSI202 / FSI637 / FSI82 / ROE _AFSI_PT | S11 | `IMF_NFC_ICR_`, `IMF_NFC_DEBT_EQ_`, `IMF_NFC_DEBT_GDP_`, `IMF_NFC_ROE_` | corporate balance sheet (16-34 countries) |

**Gotchas**
- **User-Agent:** requests without a User-Agent get HTTP 403. `USER_AGENT` in `base.py` is
  generic and contains no personal details.
- **Key length:** the key has exactly **four** dimensions, `COUNTRY.SECTOR.INDICATOR.FREQUENCY`.
  A five-part key returns HTTP 400 ("more than expected 4 dimension(s)").
- **Time values:** the observation time list is not sorted. Map each observation index through
  `structures[0].dimensions.observation[0].values[i].value`; never take the maximum index as the
  latest period.
- **Truncation:** large unfiltered requests can be cut off mid-JSON. `_download` validates the JSON
  before caching, and each request asks for one indicator at a time.
- **Codes:** country codes are ISO3, mapped with `to_iso2`. IMF aggregates such as `G163` are
  dropped.
- **Indicator names:** the data message carries codes only. The names are in the 2.1 structure
  call, `…/sdmx/2.1/dataflow/IMF.STA/FSIC/latest?references=all` (3 MB).
- **Frequency:** quarterly only. Countries that report household / corporate series annually are
  not covered.

## 3. OECD — bankruptcies, unemployment, leading indicators (`oecd.py`)

- **What it is:** OECD Data Explorer SDMX REST.
- **Endpoint:** `https://sdmx.oecd.org/public/rest/data/<AGENCY>,<DSD>@<DF>,/<key>?...&format=csvfile`.

| Query | Key | Series id | Notes |
|---|---|---|---|
| `DSD_TIE@DF_TIE` timely indicators of entrepreneurship | `Q..BANKRUPTCIES._T._T..N.` | `OECD_BANKRUPTCIES_<CC>` | count per quarter, not seasonally adjusted; ~24 countries |
| `DSD_LFS@DF_IALFS_UNE_M` monthly unemployment | `.UNE_LF_M...Y._T.Y_GE15..M` | `OECD_UNEMP_<CC>` | 15+, SA; ~40 areas incl. EA20 → XM |
| `DSD_STES@DF_CLI` leading indicators | `.M.LI...AA...H` | `OECD_CLI_<CC>` | amplitude-adjusted, LTA = 100; ~17 economies |

**Gotchas**
- **Filter the key:** an unfiltered `DF_TIE` download is about 100 MB, so always filter. The
  legal-form dimension varies by country.
- **Legal form:** `parse_bankruptcies` keeps the country's total (`_T`) where reported, else
  limited-liability (`LL`), else unspecified (`_X`). Series are therefore consistent within a
  country, not across countries.
- **Sub-national rows:** `DE1`, `FRB` and similar codes are dropped by `_iso2`.
- **Stale or missing countries:** Japan, Korea and China are absent. Italy stops in 2021, Poland
  in 2018, and the UK (LL) in 2025Q3; the UK Insolvency Service source fills the UK.

## 4. ECB — NPL ratios by borrower, bank lending survey (`ecb.py`)

- **Endpoint:** `https://data-api.ecb.europa.eu/service/data/<FLOW>/<key>?format=csvdata`.

**SUP — supervisory banking statistics**
- **Key dimensions (12):** `FREQ.REF_AREA.COUNT_AREA.COUNTERPART_SECTOR.CB_ITEM.SBS_BREAKDOWN.SBS_DI_1.SBS_DI_2.CB_EXP_TYPE.DATA_TYPE.BS_SUFFIX.SBS_SAMPLE_TYPE`.
- **Query:** `Q..W0.S11+S14+_Z.I7005+I7006+I7007+I7008._T.ALL._Z._Z._Z.PCT.C`.

| Item × counterparty | Series id |
|---|---|
| I7005 × S11 / S14 / _Z | `ECB_NPL_NFC_`, `ECB_NPL_HH_`, `ECB_NPL_ALL_` |
| I7006 × S14 (mortgages) | `ECB_NPL_MORTGAGE_` |
| I7007 × S14 (consumer credit) | `ECB_NPL_CONSUMER_` |
| I7008 × S11 (SMEs) | `ECB_NPL_SME_` |

**BLS — bank lending survey**
- **Key dimensions (10):** `FREQ.REF_AREA.BANK_SELECTION.BLS_ITEM.BLS_COUNT.BLS_COUNT_DETAIL.TIME_HORIZON.EFFECT_DOMAIN.MARKET_ROLE.BLS_AGG_METHOD`.
- **Query:** `Q..ALL.O+Z.E+H.Z+H+C.B3.ST.S.FNET+WFNET`.
- **Series:**
  - enterprise standards = item `O`, count `E`, detail `Z` → `ECB_BLS_STD_NFC_`;
  - household standards = item **`Z`** (not `O`), count `H`, detail `H` (house purchase) /
    `C` (consumer) → `ECB_BLS_STD_MORTGAGE_`, `ECB_BLS_STD_CONSUMER_`.
- **Aggregation:** countries use `FNET`. The euro area (`U2` → `XM`) uses the weighted `WFNET`.
  Positive = tightening.

**Gotchas**
- **Short history:** the by-borrower NPL ratios (I7005-I7008) **start in 2020Q2**. The older ECB
  item I7000 also starts 2020Q2, so no splice is possible. The IMF NPL ratio carries the long
  history.
- **Missing code:** `KA325` returns "No Series" (HTTP 404).
- **Banking union:** `B01` (the banking-union aggregate) is stored as `XM`.
- **Key length:** a key with the wrong number of dimensions returns HTTP 400 with "Mismatch between
  the number of dimensions". Count the dots.
- **Code lists:** fetch them with `…/service/datastructure/ECB/ECB_SUP1?references=codelist`
  (or `ECB_BLS1`).

## 5. Eurostat — bankruptcy and registration indices (`eurostat.py`)

- **Endpoint:** `https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/sts_rb_q?unit=I21&s_adj=SCA&nace_r2=B-S_X_O_S94&sinceTimePeriod=2000-Q1`.
- **Format:** JSON-stat 2.0.
- **Series:** `ESTAT_BANKRUPTCY_IDX_<CC>` (`indic_bt` BKRT) and `ESTAT_REGISTRATION_IDX_<CC>`
  (REG). Both are an index (2021 = 100), seasonally and calendar adjusted, from 2015Q1, for about
  35 countries.

**Gotchas**
- **Value layout:** values sit in a flat dictionary keyed by the row-major position across
  `id` / `size`. `parse_jsonstat` rebuilds the combinations, ordering each dimension by its
  category index.
- **Country codes:** `EL` = Greece → `GR`; `UK` → `GB`; `EA20` → `XM`. Other euro-area / EU
  aggregates are dropped.
- **Index, not a rate:** compare a country only with its own history. The level of the index says
  nothing across countries.

## 6. UK Insolvency Service (`national.py`, `UKInsolvencySource`)

- **What it is:** official monthly statistics.
- **How it is fetched:** each release's "Long-Run Series in CSV Format" attachment has a URL that
  **changes every month**. The loader finds it each time:
  1. Fetch the collection page (`/government/collections/company-insolvency-statistics-releases`,
     or `individual-…`) and take the first `/government/statistics/…` link, the latest release.
  2. Call `https://www.gov.uk/api/content<that path>` and pick the attachment whose title starts
     with "Long-Run Series in CSV".

| Series id | Definition | Concept |
|---|---|---|
| `UKINS_COMPANY_GB` | company insolvencies / month: England & Wales SA + Scotland + NI (both NSA) | bankruptcies (NFC) |
| `UKINS_COMPANY_RATE_EW` | per 10,000 active companies, 12-month rolling | insolvency_rate |
| `UKINS_PERSONAL_EW` | individual insolvencies / month (bankruptcies + DROs + IVAs), E&W, SA | personal_insolvencies (HH) |
| `UKINS_PERSONAL_RATE_EW` | per 10,000 adults, 12-month rolling | personal_insolvency_rate |

**Gotchas**
- **Suppressed cells:** marked `[x]` / `[z]`, read as missing. Missing Scotland / NI values count
  as 0 in the GB sum.
- **Breaks in the levels:**
  - the 2009 introduction of debt relief orders;
  - 2017 bulk company liquidations (CVLs);
  - COVID-era support;
  - the 2010s IVA boom, which reflects the debt-advice industry as much as distress.
- **Use changes, not levels.**

## 7. Bank of Japan Tankan (`national.py`, `BoJTankanSource`)

- **Endpoint:** `https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=json&lang=en&db=CO&code=TK99F0000612GCQ00000&startDate=199001`.
- **Series:** `BOJ_TANKAN_LENDING_JP` = "D.I. / Lending Attitude / All Enterprises / All
  industries / Actual result", **negated** (severe minus accommodative), so positive = tighter,
  like the ECB BLS. Concept `lending_standards`, NFC.

**Gotchas**
- **Dates:** `SURVEY_DATES` are `YYYYQQ` (for example `202604` = 2026Q4).
- **Metadata size:** `getMetadata?db=CO` is about 100 MB; use it only to look up codes. In a code
  such as `TK99F0000612GCQ00000`, `0612` is the lending attitude item.
- **No bankruptcy series:** Japan has no machine-readable corporate bankruptcy series. Tokyo
  Shoko Research and Teikoku Databank publish press releases only, and e-Stat needs a registered
  appId. This gap is recorded in `docs/INTERNATIONAL.md`.

## 8. JST Macrohistory Database (`crises.py`, `JSTSource`)

- **What it is:** Jordà, Schularick & Taylor, Release 6. Annual data, 1870-2020, 18 advanced
  economies.
- **What it provides:** crisis dates (`crisisJST`), plus bank loans (total `tloans`, household
  `thh`, business `tbus`), GDP, CPI, house prices (`hpnom`), unemployment and real GDP
  (`rgdpbarro`).
- **Endpoint:** `https://www.macrohistory.net/app/download/9834512569/JSTdatasetR6.xlsx`.
- **Series ids:** `JST_{LOANS_GDP,HH_LOANS_GDP,BUS_LOANS_GDP,REAL_LOANS,HPI_REAL,UNEMP}_<CC>`.
  These are annual and **not** part of the quarterly panel.

**Gotchas**
- **New releases:** when R7 appears, the download URL changes, so update `JST_URL`. The site's
  `.dta` link is served as `text/html` (it is still a Stata file); the loader uses the xlsx.
- **World Wars:** 1914-1919 and 1939-1947 are excluded in the modeling code (`modeling.WARS`).

## 9. ESRB European financial crises database (`crises.py`, `ESRBCrisesSource`)

- **Endpoint:** `https://www.esrb.europa.eu/pub/fcdb/esrb.fcdb20220120.en.xlsx`. The release date
  is part of the URL; for a newer release, check
  `https://www.esrb.europa.eu/pub/financial-crises/html/index.en.html`.
- **What it provides:** the sheet "Systemic crises" gives monthly start and end dates, 1970-2021.

**Gotchas**
- **Country codes:** `UK*` → `GB`.
- **Header row:** the first row after the header holds explanatory notes and is skipped.
- **COVID:** a 2020-03 COVID episode is listed for every country. It is flagged (`covid=True`) and
  excluded from modeling targets.
- **End date:** since 2026-12-20 this is the "System back to 'normal'" date, not the end of crisis
  management. That way `crisis_indicator` masks the post-crisis adjustment too, as Lo Duca et al.
  (2017 p. 12) intend.

## 10. Laeven-Valencia systemic banking crises (`crises.py`, `laeven_valencia()`)

- **What it is:** Laeven & Valencia (2026), "Systemic Banking Crises: 1970-2025" (previous
  edition: IMF WP 18/206). About 150 countries including emerging markets. This is the only
  source of EM crisis labels.
- **Access — by hand:** the IMF site **refuses scripted downloads (HTTP 403)**. The user saved
  `SYSTEMIC_BANKING_CRISES_DATABASE_2026.xlsx` from the paper's page. It is copied to
  `data/manual/laeven_valencia_2026.xlsx`, and `data/manual/` is git-ignored. **On a new machine,
  download it again in a browser and put it there**; without it, EM countries have no crisis labels.
- **Parsing:** the sheet "Crisis Resolution and Outcomes" has one row per crisis, with Country
  (column 0), Start (column 2) and End (column 3).
  - **Footnotes**, verified 2026-12-20 in the file's XML (openpyxl's read-only mode truncates that
    cell): "5/ We truncate the duration of crises at 5 years, starting with the first crisis year."
    and "6/ Borderline cases."
  - **5/ on an end year** (56 rows) means the duration was capped at 5 years, so the end is a
    lower bound. The end date is kept.
  - **5/ or 6/ on a country name** (13 rows) marks a borderline case. These are kept and labelled
    `LV-borderline`; `laeven_valencia(include_borderline=False)` drops them. Other markers on names
    (for example Armenia's 4/) are data notes, not status.
  - An end of "…" means the crisis is ongoing, so there is no end date.
  - Twelve country names need aliases (`LV_ALIASES`): Korea, Russia, Vietnam, Türkiye, and so on.
- **Definition** (2018 p. 4): "a banking crisis as an event that meets two conditions: 1)
  Significant signs of financial distress in the banking system … 2) Significant banking policy
  intervention measures in response to significant losses in the banking system." Full thresholds
  are in `knowledge/papers/laeven-valencia-2018.md`.

## Merging the crisis databases

- **Function:** `crisis_events()` merges JST, ESRB and LV.
- **Rule:** same-country events starting within 24 months of each other are merged, keeping the
  earliest start and listing all sources.
- **Result:** 277 events in 122 countries, of which 27 are COVID-flagged.
- **Targets:** `crisis_indicator()` turns events into forward targets. It masks quarters during a
  crisis and windows that run past the databases' coverage.

---

## What we looked for and could not get (free)

| Wanted | Status |
|---|---|
| Speculative-grade default rates by country (Moody's, S&P) | proprietary; substitutes are bankruptcies, NPL changes and DSRs |
| European high-yield spreads with long history | the FRED endpoint caps ICE BofA OAS at about 3 years |
| Consumer credit bureau delinquency outside the US | not public |
| Japan bankruptcy counts | TSR / TDB publish press articles only; the SME Agency's statistics page (chusho.meti.go.jp) returns HTTP 403 to scripts; e-Stat needs a registered appId (free) |
| Korea bankruptcy / insolvency series | Bank of Korea ECOS and Statistics Korea KOSIS APIs need a free registered key — **user action**: register, put the key in `.env`, and a loader can be added |
| China corporate default / bankruptcy series | no free machine-readable source found |
| Real-time vintages of credit / NPL data | publishers serve final data only; macrobot keeps its own weekly panel vintages from 2026-12-20 (`data/cache/intl/vintages/`, `panel.load_vintage(as_of)`) |
| Laeven-Valencia by script | the IMF blocks it; saved by hand instead (see §10) |

## Verifying everything quickly

```
python scripts/check_intl_sources.py            # cache-only status of every source and artifact
python scripts/check_intl_sources.py --refresh  # same, re-downloading stale sources
python scripts/update_intl.py --modeling        # rebuild panel, coverage report, modeling tables
pytest tests/test_intl_*.py                     # offline parser tests (fixtures in tests/fixtures/intl/)
```

Each loader can also be exercised alone:

```python
from macrobot.data.intl.ecb import ECBSource
s = ECBSource(); s.tidy(); print(s.errors); print(s.catalog())
```
