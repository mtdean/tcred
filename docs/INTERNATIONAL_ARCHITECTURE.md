# International credit cycles: architecture and handover guide

> **Read this first** if you are taking over the international credit-cycle work.
> * `docs/INTERNATIONAL_SOURCES.md`: every external source, field by field.
> * `docs/INTERNATIONAL.md`: plan, build log and findings.
> * **`docs/world_credit_view.md`** — the one-page answer: every country's corporate and household
>   cycle, projected losses, crisis risk and watch level (generated daily).
> * Generated reports (rewritten daily — do not edit):
>   * `docs/international_coverage.md`
>   * `docs/international_modeling_data.md`
>   * `docs/international_validation.md`
>   * `docs/panel_local_projections.md`
>   * `docs/global_local_factors.md`
>   * `docs/crisis_logit.md`

## 1. Purpose

The user's goal (2026-12-20) is to estimate where each economy is in its **corporate** and its
**household (consumer)** credit cycle, worldwide, from public data. The findings should be
surfaced in TCRED, the user's dashboard (`~/situation-monitor`).

This sits inside macrobot, the quant-macro research bot (`~/macro-research`). The US
corporate loan-level warehouse **corp-credit** (`~/corp-credit`) is a separate project. It is
moving to the user's work computer, so nothing here depends on it.

## 2. Data flow

```
 EXTERNAL SOURCES (no keys)                 LOADERS  src/macrobot/data/intl/          CACHE data/cache/intl/<name>/
 BIS bulk · IMF FSI · OECD · ECB · Eurostat ──► bis, imf_fsi, oecd, ecb, eurostat ──► raw downloads, 7-day TTL
 UK Insolvency Service · BoJ Tankan          ──► national.py
 JST · ESRB · Laeven-Valencia (hand-saved)   ──► crises.py  (events + JST annual series)
                                                     │  every loader → one tidy frame
                                                     ▼  (series_id, country, sector, concept, unit, period, value, source)
                                  panel.py  build_panel()  ──► data/cache/intl/panel.parquet
                                                     │                 └─► docs/international_coverage.md
                     ┌───────────────────────────────┼─────────────────────────────────────┐
                     ▼                               ▼                                     ▼
  models/credit/global_credit_cycle.py     data/intl/modeling.py                  crises.py crisis_events()
  signals (country-own z, signed)          quarterly_panel() ─► modeling_quarterly.parquet   (JST+ESRB+LV)
  B (build-up) / S (stress) / phase        jst_annual_panel() ─► modeling_jst_annual.parquet
        │      ▲                                     │
        │      │ LP loss pressure                    ├─► credit_cycle_validation.py ─► docs/international_validation.md
        │      │ (data/forecasts/panel_lp_pressure.csv)
        │  panel_local_projections.py  ◄─────────────┤   (also jst_lp on the raw JST file)
        │  global_local_factors.py  ◄── cycle signals
        │  crisis_logit.py  ◄── raw JST + modeling_quarterly (scoring)
        ▼
  data/forecasts/  *.csv artifacts  +  forecast store (forecasts.parquet: gcc_*, lp_*, glf_*, crisis_p_*)
        │
        └─► reporting/tcred.py  global_credit_cycle_block() ─► data/forecasts/tcred_views.json  key "global_credit_cycle"
                                                               (TCRED reads the bundle in place; no TCRED panel built yet)
```

## 3. File map

| Path | Role |
|---|---|
| `src/macrobot/data/intl/base.py` | `IntlSource` base class: the tidy schema, `cached()` download cache with TTL and stale fallback, `period_end()`, generic `USER_AGENT` |
| `src/macrobot/data/intl/countries.py` | ISO3 → ISO2 table (World Bank list + Taiwan), aggregates, `to_iso2()` |
| `src/macrobot/data/intl/{bis,imf_fsi,oecd,ecb,eurostat,national}.py` | one loader per source; each docstring lists every series id |
| `src/macrobot/data/intl/crises.py` | `JSTSource`, `ESRBCrisesSource`, `laeven_valencia()`, `merge_events()`, `crisis_events()`, `crisis_indicator()` |
| `src/macrobot/data/intl/panel.py` | `default_sources()` (the 7 panel sources), `build_panel()`, `coverage()` and its signal groups, `write_coverage_md()`, `country_name()` |
| `src/macrobot/data/intl/modeling.py` | the modeling tables and data card (lagged, expanding-window features; crisis and continuous targets) |
| `src/macrobot/models/credit/global_credit_cycle.py` | `INDICATORS` (concept → cycle, group, transform, sign), z-scoring, B / S scores, phase rule, latest table with drivers |
| `src/macrobot/models/credit/panel_local_projections.py` | panel LPs (Driscoll-Kraay), boom hinge, pooled forecasts, OOS test, `pressure()`, `jst_lp()` |
| `src/macrobot/models/credit/global_local_factors.py` | world + country factor model (ridge ALS), shares, attribution, synchronisation |
| `src/macrobot/models/credit/crisis_logit.py` | JST crisis logit (3 specs), evaluation, `score_quarterly()` |
| `src/macrobot/models/credit/financial_cycle.py` | Drehmann-Borio-Tsatsaronis medium-term financial cycle: CF band-pass of real credit, credit / GDP, real house prices; Harding-Pagan turning points; crisis check |
| `src/macrobot/models/credit/credit_cycle_validation.py` | Schularick-Taylor reproduction, Drehmann-Juselius AUCs, baselines |
| `scripts/update_intl.py [--force] [--modeling]` | refresh sources → panel → coverage report (→ crisis events, modeling tables, data card) |
| `scripts/run_panel_lp.py` · `run_global_local.py` · `run_crisis_logit.py` · `validate_intl.py` | fit a model and write its report and CSVs |
| `scripts/check_intl_sources.py [--refresh]` | health check of every source and artifact |
| `scripts/daily_refresh.sh` | the weekday job (below) |
| `tests/test_intl_*.py`, `test_global_credit_cycle.py`, `test_panel_local_projections.py`, `test_global_local_factors.py`, `test_crisis_logit.py` | offline tests; fixtures in `tests/fixtures/intl/` (including a real US / Spain 1995-2015 extract) |
| `data/manual/laeven_valencia_2026.xlsx` | hand-saved crisis workbook (git-ignored) |
| `data/cache/intl/vintages/panel_<date>.parquet` | weekly panel snapshots from 2026-12-20 (real-time history going forward; `panel.load_vintage(as_of)`) |

## 4. What runs when

**LaunchAgent `com.macrobot.daily-refresh`, weekdays at 07:00** (runs on wake if the Mac was
asleep). It runs `scripts/daily_refresh.sh`, which logs to `logs/refresh_<YYYYMMDD>.log`:

1. **International block, about 35 s.** Each step is non-blocking, and its exit code is logged as
   `--- intl <step> exit=N`:
   1. `update_intl.py --modeling`: sources re-download only when their cache is older than 7 days.
   2. `run_panel_lp.py`: **must run before step 2**, because it writes the LP loss pressure that
      the cycle model reads.
   3. `run_global_local.py`
   4. `run_crisis_logit.py`
   5. `validate_intl.py`
2. **`update_forecasts.py`** runs every registered model. Four are international:
   `global_credit_cycle`, `panel_local_projections`, `global_local_factors` and `crisis_logit`.
   Their nowcasts are appended to the forecast store, and their artifacts are written to
   `data/forecasts/`.
3. **`run_world_view.py`** joins the four models' fresh artifacts into one row per country
   (`synthesis/world_credit_view.py` → `data/forecasts/world_credit_view.{csv,json}`,
   `docs/world_credit_view.md`): phases, LP 12-quarter projections, world vs local stress, crisis
   probabilities, watch flags and a one-line note.
4. **`run_synthesis.py`** rewrites the TCRED bundle, including the `global_credit_cycle` key.

The generated `docs/*.md` reports are rewritten on every run, so they show as modified in git
until committed.

## 5. Conventions

- **Country codes:** ISO 3166 alpha-2 everywhere. `XM` = euro area (from BIS `XM`, ECB `U2` /
  `B01`, OECD / Eurostat `EA20`). Models drop the aggregates and keep two-letter alphabetic codes.
- **Sectors:**
  - `HH` households and NPISH;
  - `NFC` non-financial corporations;
  - `PNFS` private non-financial;
  - `BANKS` all bank loans;
  - `ECON` and `ALL` for economy-wide series.
- **Concepts:** a shared vocabulary across sources: `credit_gdp`, `credit_gap`, `dsr`,
  `hpi_real_yoy`, `npl_ratio`, `bankruptcies`, `bankruptcies_index`, `unemployment`,
  `lending_standards`, `personal_insolvencies`, … The cycle model, panel coverage and modeling
  tables key on `(concept, sector)`, not on series ids.
- **Series ids:** `<SOURCE>_<STEM>_<CC>` (for example `BIS_DSR_HH_GB`, `IMF_NPL_RATIO_BR`,
  `ECB_BLS_STD_NFC_XM`).
- **Signs:** the cycle model signs every indicator so that positive = more build-up or more stress.
  Interest coverage is inverted. The Tankan DI is stored already negated.
- **Lags and look-ahead:**
  - Modeling-table features are lagged one quarter and z-scored on expanding windows (real-time
    safe).
  - The descriptive cycle model and factor model use full-sample z-scores, so past values contain
    look-ahead.
  - LP and logit coefficients are full-sample. Out-of-sample tests are reported separately.

## 6. How to …

**Add a source**
1. Create a class `XSource(IntlSource)` in `data/intl/`. Give it a `name` and a `_download()`
   that is the network boundary. `_build_tidy()` must return the tidy columns, using
   `period_end()` and `to_iso2()`.
2. Pick `concept` and `sector` from the vocabulary above.
3. Add it to `panel.default_sources()`.
4. If it is a cycle signal, add an `Indicator(...)` to `global_credit_cycle.INDICATORS` and the
   group mapping in `panel.GROUPS`.
5. Add a fixture-based test (`tests/test_intl_*.py`) and a section in
   `INTERNATIONAL_SOURCES.md`.
6. Run `scripts/update_intl.py --modeling` and `scripts/check_intl_sources.py`.

**Add a cycle indicator from an existing source:** add one line to `INDICATORS`. Choose its
transform (`level`, `diff4`, `diff12`, `yoy_sum4` or `yoy_mean4`) and its sign. Modeling-table
features pick it up automatically.

**Change a model:** each model has a frozen `*Config` dataclass. Pass a modified config rather
than editing defaults, unless the default itself should change. If it should, record why in
`INTERNATIONAL.md`.

**Debug a failing source**
1. Run `python scripts/check_intl_sources.py` to see which source shows FAIL or WARN and the error.
2. Open the cache file in `data/cache/intl/<name>/`. If a refresh failed, the stale copy is still
   served, so models keep running.
3. Use the gotchas and "if it breaks" notes for that source in `INTERNATIONAL_SOURCES.md`. The
   usual causes are: endpoint moved, key dimensions changed, a URL that changes per release
   (JST, ESRB, UK), or a missing User-Agent (IMF).
4. Re-run `python scripts/update_intl.py --force --modeling`.

## 7. Decision log (why things are the way they are)

| Decision | Reason |
|---|---|
| International data lives in macrobot, not corp-credit | corp-credit moves to the work computer; macrobot stays on the user's Mac and is the modeling home |
| Countries are compared with their own history (z-scores) | levels differ too much across countries; definitions differ (NPL rules, bankruptcy law) |
| Build-up and stress are separate axes | they peak in different phases; one composite would cancel |
| Cycle model B = LP loss pressure (equal weights as fallback) | crisis AUC 0.73-0.76 vs 0.57-0.66 for equal weights |
| LP country forecasts use a pooled intercept, not country effects | fixed effects carried each sample's drift into forecasts and lost out of sample |
| Factor model uses ridge-penalised, capped loadings | unpenalised ALS let short series take loadings in the hundreds and bent the world factor into a step |
| Raw BIS credit gap in models, DSR as deviation from own mean | validation: z-scoring the gap loses signal; the DSR level is uninformative but its deviation is the best 1-4 quarter crisis signal |
| COVID-2020 crises excluded from targets | policy-induced, not credit-cycle events |
| Crisis logit estimated on JST (annual, 1870-) | far more busts than the post-1990 quarterly panel |

## 8. Relationship to other repositories

- **corp-credit** (`~/corp-credit`, moving to the work computer): US corporate loan-level
  warehouse plus a loss engine. Its private-credit cycle reading (BDC reported non-accruals since 2026-12-20, `z_private`,
  `z_mm`) is the US analogue of the stress side here. macrobot never imports it. Anything needed
  from it after the move must be copied over or rebuilt from public data.
  - **One file flows the other way (2026-12-20):** `scripts/export_scenarios_for_corpcredit.py`
    (`reporting/scenario_export.py`, run in the daily refresh) writes
    `data/forecasts/scenario_paths_for_corpcredit.json`. That file holds the Fed baseline and
    severely adverse unemployment, BBB−10y spread, GDP and 10-year paths, schema
    `macro_scenario_paths/1`.
  - **corp-credit's side:** `corpcredit macro-scenarios` maps the paths onto its credit factor Z.
  - **After the move,** copy the file to the work computer.
- **situation-monitor / TCRED** (`~/situation-monitor`): downstream only. It reads
  `data/forecasts/tcred_views.json` (key `global_credit_cycle`). A TCRED world-view panel has not
  been built; it was deferred while another session had uncommitted frontend edits there.

## 9. Known limitations

- Crisis labels for emerging markets depend on the hand-saved Laeven-Valencia file.
- ECB by-borrower NPLs start only in 2020Q2.
- Japan, Korea and China lack bankruptcy data.
- All data are final, not real-time vintages; BIS and IMF revise.
- JST covers 18 advanced economies, so crisis-logit scores for EMs extrapolate.
- The global credit term dominates the logit, which today puts every country's crisis probability
  very low.
- Out of sample, build-up indicators do not beat the outcomes' own recent dynamics as point
  forecasts. The response paths and rankings are the robust outputs.
