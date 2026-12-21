# Text pipeline: commentary into numbers (runbook)

How macrobot turns unstructured text (Fed Beige Book, FOMC statements, minutes and press
conferences, Fed speeches, company earnings releases) into scores, how those scores are tested,
and how to run all of it on another machine. Written for the handoff to the work machine:
everything a fresh clone needs is here or linked from here.

Last updated 2026-12-20. Owner of the decisions: the user. Browsable copy of this runbook (setup
checklist, copy buttons): https://claude.ai/artifact/3ubCzsVBEVVeTMz4RneTuS, source
`docs/text_pipeline_runbook.html` (republish to that URL after editing). Companion docs:
`docs/STATUS.md` (whole-repo state), the work transcript-feed plan
(https://claude.ai/artifact/BYdrep1HwyxGPtLKVD8H3A).

---

## 1. What it does, in one picture

```
 public text sources              shared text tools (src/macrobot/text/)        models (h=0 readings)
 ───────────────────              ──────────────────────────────────────        ─────────────────────
 Beige Book (8/yr, 2001+) ──┐     clean.py    PDF word repair, sentences,      beige_book_topics
 FOMC statements (2002+)  ──┤                 boilerplate filter               fomc_stance
 FOMC minutes (2000+)     ──┼──▶  topics.py   topic tags + rising/easing  ──▶  fed_speeches
 Press conferences (2011+)──┤     stance.py   hawk/dove word list              earnings_tone
 Board speeches (2006+)   ──┤     scoring.py  FinBERT (pinned) + score cache        │
 Earnings releases (2004+)──┘     llm.py      Claude Haiku, live only               │
                                  beige_book.py  District splitter                  ▼
                                                                    forecast store + artifacts
                                                                    (data/forecasts/*.csv)
                                                                              │
                                                     reporting/tcred.py blocks ▼
                                                     TCRED → Forecasts → Commentary tab
```

Every score is first a **display and watch-list indicator**. A score is allowed to feed a
forecasting model only after it beats that model without it, out of sample (§7). So far none has
passed; all four text models are labelled `experimental`.

## 2. The two rules that shape everything

1. **No hindsight in anything that is backtested.** FinBERT (tuned on financial news written
   before 2014) and the dictionaries only see words, so scoring a 2008 document with them is
   clean. An LLM reading a 2008 document knows what happened next. So:
   - model inputs and every backtest use FinBERT or dictionaries only;
   - Claude Haiku reads only documents released on or after `LIVE_START = 2026-11-25`
     (`text/llm.py`); the code refuses older ones;
   - Haiku output is display-only until about 8 quarters of live record show it forecasts better
     than FinBERT.
2. **Same test for every score** (`scripts/validate_*.py`): expanding-window out-of-sample
   comparison against the same model without the score, Diebold-Mariano t with Newey-West lags,
   specification search disclosed in the model docstring. Promotion needs DM t < −1.65 and no
   subperiod worse by more than 5%.

## 3. Components

### 3.1 Shared tools: `src/macrobot/text/`

| Module | What it does | Key names |
|---|---|---|
| `clean.py` | Repairs PDF-split words ("Reser ve", "deterio - ration") using word counts from clean HTML-era text; splits sentences with abbreviations protected; drops boilerplate (URLs, page furniture, letter-spaced headers). | `WordRepair`, `split_sentences`, `is_boilerplate` |
| `topics.py` | Topic tags by keyword rules (overall, labor, wages, prices, consumer, manufacturing, housing, CRE, credit quality, lending, outlook) and a rising/easing direction per sentence. | `TOPICS`, `tag_topics`, `direction` |
| `scoring.py` | FinBERT `ProsusAI/finbert` at revision `0bc2ac10dda6…`, batched on MPS/CUDA/CPU; a lexicon stand-in for tests; an on-disk cache keyed by sentence hash, saved every 4,096 sentences. | `FinbertScorer`, `LexiconScorer`, `CachedScorer`, `FINBERT_REVISION` |
| `stance.py` | Hawk/dove scorer for central-bank text: policy language plus inflation/activity with a direction; the unemployment clause is scored on its own (low = hawkish). | `StanceScorer`, `StanceLexicon` |
| `beige_book.py` | Splits a Beige Book into the National Summary and 12 Districts across all three layouts (2001-10 HTML, 2011-16 HTML, 2017+ PDF). | `split_districts`, `release_sentences` |
| `llm.py` | Claude Haiku (`claude-haiku-5-5`, structured output, effort low): Beige Book topic reads and FOMC/speech stance reads. Dates and years masked. Append-only parquet caches. On/off switch. | `LlmReader`, `FomcLlmReader`, `llm_enabled`, `LIVE_START` |

### 3.2 Data sources: `src/macrobot/data/`

| Module | Source | Coverage | Point-in-time date | Notes |
|---|---|---|---|---|
| `beigebook.py` | federalreserve.gov Beige Book (HTML; PDF from 2017) | 207 reports, 2001-01 → 2026-11 | release date | pre-existing; text cached once |
| `fomc.py` | Fed FOMC calendars (current + `fomchistorical{YEAR}.htm`) | 203 statements (2002+), 214 minutes (2000+), 96 press conferences (2011+) | statements/press conf: meeting day; **minutes: release date** from "(Released …)" (fallback meeting + 21 days) | statements must mention "federal funds rate"; press conferences keep the Chair's words only |
| `fed_speeches.py` | Board yearly speech indexes (`{YEAR}speech.htm` ≤2010, `{YEAR}-speeches.htm` 2011+) | 1,358 speeches 2006+ (564 policy speeches scored) | speech date | Chair role read from the speaker line; Reserve Bank presidents not covered |
| `edgar_earnings.py` | SEC `data.sec.gov/submissions` + filing `index.json` / `-index.htm`, 8-K Item 2.02 Exhibit 99 | 7,544 releases, 87 companies in 7 groups, 2004-08 → now | filing date; a release reports the previous calendar quarter | needs `EDGAR_USER_AGENT`; survivorship bias (today's registrants only) |

### 3.3 Models

| Model id | File | Scorer | Output (forecast rows, all h=0) | Status |
|---|---|---|---|---|
| `beige_book_topics` | `models/macro/beige_book_topics.py` | FinBERT; Haiku live | `bbt_<topic>_{tone,tone_z,tone_chg,neg_share,national}`, `bbt_{prices,wages}_direction`, `bbt_<topic>_llm_{direction,neg_share}` | experimental, display only |
| `fomc_stance` | `models/macro/fomc_stance.py` | stance dictionary; Haiku live | `fomc_<kind>_{index,z,chg}`, `fomc_stance_z`, `fomc_<kind>_llm_stance` | experimental, display only |
| `fed_speeches` | `models/macro/fed_speeches.py` | stance dictionary; Haiku live | `fed_speech_{stance_45d,stance_z,dispersion_45d,n_45d,chair}` | experimental, display only |
| `earnings_tone` | `models/credit/earnings_tone.py` | FinBERT + guidance/credit regexes | `et_<group>_<topic>_{tone,tone_z,tone_chg}`, `et_<group>_{guidance_net,credit_phrases_per_k,uncertainty_per_k}` | experimental, display only |

All four are registered in `forecasts/registry.py`, so `scripts/update_forecasts.py` (and the
daily refresh) runs them. Each writes artifacts to `data/forecasts/` (names in §6).

## 4. Setting up a new machine (work machine checklist)

1. **Clone and install**
   ```bash
   git clone <repo> tcred && cd tcred/macrobot        # macrobot is one folder of the tcred monorepo
   python3 -m venv .venv && source .venv/bin/activate
   pip install -e '.[dev,text]'          # text = torch, transformers, anthropic, pypdf
   ```
   torch is about 2 GB with dependencies. Behind a proxy: set `HTTPS_PROXY` and, if the proxy
   re-signs TLS, `REQUESTS_CA_BUNDLE` / `PIP_CERT` to the firm's CA file.
2. **Keys.** `import macrobot` reads `~/.config/tcred/shared.env` (the monorepo's shared key file;
   see the root `MOVING.md`) and then `macrobot/.env` (git-ignored; never commit it), which wins.
   On a machine without the shared file, put them in `macrobot/.env`:
   ```bash
   FRED_API_KEY=...                       # required (free, fred.stlouisfed.org)
   EDGAR_USER_AGENT="yourfirm research you@yourfirm.com"   # required for SEC (fair-access rule)
   # optional:
   ANTHROPIC_API_KEY=...                  # Haiku layer; leave unset if not allowed
   MACROBOT_LLM=off                       # force the Haiku layer off even if a key is set
   MACROBOT_FINBERT_PATH=/path/to/tcred/macrobot/models/finbert   # offline FinBERT
   ```
3. **Bring the caches and the model** (skips about 3 hours of downloads, works without
   Hugging Face). On this machine:
   ```bash
   python scripts/text_pipeline_bundle.py export          # caches + FinBERT, ~470 MB
   python scripts/text_pipeline_bundle.py export --no-model   # caches only, ~45 MB + earnings
   ```
   Copy `dist/text_pipeline_bundle_<date>.tar.gz` across (public data and an Apache-2.0 model;
   no secrets, no desk files). On the work machine:
   ```bash
   python scripts/text_pipeline_bundle.py import dist/text_pipeline_bundle_<date>.tar.gz
   ```
   It prints the `MACROBOT_FINBERT_PATH=` line to add to `.env`.
4. **Check**
   ```bash
   python scripts/text_pipeline_check.py          # or --offline to skip network probes
   ```
   One line per check, with the fix for anything not OK. On this machine all 22 checks pass.
5. **Run** (§5). If the work network blocks federalreserve.gov or sec.gov, run with cached data
   only: every `from_fred` accepts `refresh=False`, and the validation scripts already use it.

**If the work machine may not send text to an outside API:** set `MACROBOT_LLM=off` (or leave
`ANTHROPIC_API_KEY` unset). Every model still runs; the Haiku columns and panels are simply empty.
FinBERT runs locally and sends nothing anywhere.

## 5. Running it

| Task | Command | Time (this Mac) |
|---|---|---|
| Health check | `python scripts/text_pipeline_check.py` | ~20 s |
| Run one text model, append to the store, export TCRED | `python scripts/update_forecasts.py --models beige_book_topics` (or `fomc_stance`, `fed_speeches`, `earnings_tone`) | seconds once cached |
| Run everything (what the daily job does) | `scripts/daily_refresh.sh` (zsh; never `bash`) | ~1-6 min |
| Rebuild the TCRED bundle | `python scripts/run_synthesis.py` | ~30 s |
| Validation reports | `python scripts/validate_beige_book_topics.py`, `validate_fomc_stance.py`, `validate_fed_speeches.py`, `validate_earnings_tone.py` | 1-5 min each |
| First-ever download | runs automatically inside the models; or pre-fetch: `FomcSource().documents()`, `FedSpeechSource().speeches()`, `EdgarEarningsSource().releases()` | Beige Book ~10 min, FOMC ~10 min, speeches ~25 min, earnings ~2 h |
| First FinBERT pass | automatic; Beige Book 162,851 sentences ≈ 6 min on Apple MPS (CPU: ~30-60 min) | |
| Move to another machine | `python scripts/text_pipeline_bundle.py export|import` | ~1 min |
| Tests (offline) | `pytest tests/test_text.py tests/test_fomc_stance.py tests/test_fed_speeches.py tests/test_earnings_tone.py` | ~2 s |

Daily refresh: `scripts/daily_refresh.sh` sources `.env` and runs `update_forecasts.py`, which
runs every registered model, the text models included. New Beige Books, FOMC documents,
speeches and earnings releases are picked up automatically; only new sentences are scored, and
Haiku reads only new documents.

## 6. Files, caches and outputs

| Path | What | Size now | Committed? |
|---|---|---|---|
| `data/cache/beigebook/` | Beige Book text per release + year index pages | 24 MB | no (git-ignored) |
| `data/cache/fomc/` | `{statement,minutes,presconf}_{date}.txt` + calendar pages | 17 MB | no |
| `data/cache/fed_speeches/` | `{speaker}_{date}{suffix}.txt` + year indexes | 33 MB | no |
| `data/cache/edgar_earnings/` | `{TICKER}_{date}_{accession}.txt`, `submissions_{cik}.json`, `.none` markers for filings without an exhibit | 63 MB+ | no |
| `data/cache/text_scores/finbert_0bc2ac10dda6.parquet` | FinBERT scores by sentence hash (pos, neg, neu) | ~10 MB+ | no |
| `data/cache/text_scores/llm_{beige_book,fomc}.parquet` | Haiku reads (append-only; keyed by release, section/kind, model, prompt version) | small | no |
| `models/finbert/` | local FinBERT snapshot after a bundle import | 418 MB | no (`/models/` ignored) |
| `data/forecasts/beige_book_topics_{history,district_latest,district_history,quotes,llm_latest}.csv` | artifacts for TCRED | | no |
| `data/forecasts/fomc_stance_{documents,quotes,llm}.csv` | artifacts | | no |
| `data/forecasts/fed_speeches_{list,daily,speakers,llm}.csv` | artifacts | | no |
| `data/forecasts/earnings_tone_{scores,quotes,latest}.csv` | artifacts; `earnings_tone_scores.csv` is in the transcript-feed layout (§9) | | no |
| `data/forecasts/*_validation.csv` | validation outputs | | no |
| `data/forecasts/tcred_views.json` | TCRED bundle; keys `beige_book_topics`, `fomc_stance`, `fed_speeches`, `earnings_tone` + `methodology` entries | | no |

## 7. Validation results (all as known at the time; pandemic months excluded where noted)

**Beige Book topics** (`validate_beige_book_topics.py`, monthly 2001-2026)

| Score → target | Corr |
|---|---|
| overall tone → real GDP growth, same year (Balke-Petersen check) | +0.56 |
| housing tone → housing starts growth, next 12 months | +0.36 |
| outlook tone → GDP growth, next 12 months | +0.24 |
| labor tone → Δ unemployment, 6 months | −0.24 (right sign) |
| credit-quality tone → Δ card charge-offs, 12 months | −0.21 (right sign) |
| consumer tone → real PCE growth, 6 months | +0.12 |
| prices direction → Δ core PCE inflation | +0.04 (barely) |
| wages direction → wage growth | −0.03 (wrong sign) |

Out of sample, labor tone in `unemployment_direct`: RMSE −2 to −5% over 2006-2026
(DM t −1.7 to −2.5) but +7 to +27% since 2022 → fails the subperiod rule. Tried and disclosed:
labor negative share; labor tone with labor-shortage sentences flipped.

**FOMC stance** (`validate_fomc_stance.py`): statement-day 2-year yield move vs stance change
corr +0.13 (2002-10 +0.17, 2011-19 −0.18, 2020+ +0.33); press conferences add a little
(+0.18). Funds-rate forecast beyond bill/note yields: RMSE ratio 1.00-1.03, no gain.

**Fed speeches** (`validate_fed_speeches.py`): moves with the 2-year yield between meetings
(+0.23) but leads neither the next statement (−0.05) nor the statement-day move (+0.01); Chair
speech days +0.12; funds-rate forecast 2-4% worse out of sample.

**Earnings releases** (`validate_earnings_tone.py`, 7,544 releases, quarterly 2004-2026, out of
sample 2010+ vs the target's own last change): nothing passes.

| Score → target | Corr | Out of sample (RMSE vs base) |
|---|---|---|
| BDC credit tone → Δ Baa-Treasury spread, 2 quarters | −0.48 (right sign) | −4% 2010-26, −20% 2010-17, +9% 2018+ → fails subperiod rule |
| Banks credit tone → Δ all-loan charge-offs, 4q | +0.29 (wrong sign) | +1% |
| Card lenders credit tone → Δ card charge-offs, 4q | +0.35 (wrong sign) | 0% |
| BDC credit tone → Δ C&I charge-offs, 4q | +0.36 (wrong sign) | +9% |
| Credit tone change (3 variants) | +0.07 to +0.23 | −2% to +1% |
| Homebuilders demand tone → housing starts growth, 4q | +0.41 | +39% (loses to momentum) |
| Retail demand, transports demand, staffing demand, results tone, guidance → their targets | −0.19 to +0.03 | 0% to +5% |

Read: credit tone is highest at the bottom of the loss cycle (management sounds best just before
losses turn), so levels are a reversal signal, not a lead. BDC credit tone vs spreads is the
strongest text signal found so far and worth re-testing as the live record grows.

## 8. Dashboard (TCRED)

Forecasts → **Commentary** tab (`frontend/src/pages/ForecastsPage.tsx`, view key `commentary`),
top to bottom:

| Panel | Component | Reads (`tcred_views.json` key) |
|---|---|---|
| FOMC Stance | `components/macro/FomcStancePanel.tsx` | `fomc_stance` |
| Fed Speeches | `components/macro/FedSpeechesPanel.tsx` | `fed_speeches` |
| Beige Book | `components/macro/BeigeBookTopicsPanel.tsx` | `beige_book_topics` |
| Earnings Releases | `components/macro/EarningsTonePanel.tsx` | `earnings_tone` |

Types for these blocks live in the panel files (not `lib/types.ts`, which other sessions edit).
To see changes: `POST /api/macro/forecasts/refresh` on the TCRED backend, then reload. For
headless screenshots use a fresh Chrome profile (`--user-data-dir=<tmp>`); the default profile
caches the API response and shows stale data.

## 9. The work transcript feed: how it plugs in

The plan (https://claude.ai/artifact/BYdrep1HwyxGPtLKVD8H3A) has the work machine score
transcripts and send back only aggregate CSVs. `earnings_tone` is the reference implementation of
that job on public data:

- same steps: clean → topic tags (`text.topics.TOPICS` + `EARNINGS_TOPICS`) → FinBERT at the
  pinned revision → guidance and credit-phrase counts → firm-equal-weighted group × quarter ×
  topic cells;
- same output columns: `quarter, asof, complete, group, topic, scorer, scorer_version, n_firms,
  n_sentences, net_tone, uncertainty_per_k, guidance_net, credit_phrases_per_k` (the transcript
  CSV adds `net_tone_qa`, `qa_minus_prepared`, `analyst_pressure`);
- same groups (`data.edgar_earnings.GROUPS`).

On the work machine, the transcript job can import `macrobot.text` and
`macrobot.models.credit.earnings_tone` (`release_rows`, `aggregate`) and feed transcripts in place
of press releases, adding speaker segmentation (prepared remarks vs Q&A). Only the aggregate CSV
returns, to `data/desk/private/transcripts/` (git-ignored), with at least 5 firms per cell.

## 10. Troubleshooting (things that actually happened)

| Symptom | Cause | Fix (already in code unless noted) |
|---|---|---|
| Quotes show "Reser ve", "repor ts", "deterio - ration" | PDF extraction splits words at kerning gaps and line breaks | `WordRepair` (pairs, trailing hyphens, spaced hyphens) |
| A long FinBERT run lost all progress when stopped | scores were saved only at the end | cache saves every 4,096 sentences |
| FinBERT looked stuck at low memory | weights sit in GPU memory on Apple MPS; RSS stays ~180 MB | none needed; check the cache file growing |
| `gtfintechlab/FOMC-RoBERTa` 401 | gated repo, CC-BY-NC licence (non-commercial) | not used; dictionary instead |
| 2006-10 FOMC statements missing | old path `/newsevents/press/monetary/{date}a.htm` (`b` for calls) | pattern added |
| Minutes given a neighbouring meeting's release date | "(Released …)" search window too wide | release must be 1-75 days after the meeting |
| Powell shown as Chair in late 2026 | Chair terms were hard-coded | role read from the speech index speaker line; table updated (Warsh from 2026-06) |
| Credit-quality tile said "1 of 1 Districts" | 3-sentence District minimum; credit quality gets 1-2 sentences per District | minimum 1 |
| Dashboard screenshot stale after refresh | Chrome profile cache | fresh `--user-data-dir` |
| `ls … | grep` printed nothing | `ls` is aliased in this shell | use `/bin/ls` in scripts |
| `.gitignore` rule `models/` would have hidden new `src/macrobot/models/*` files | unanchored pattern | `/models/` |
| Big banks slow in the earnings download | dozens of submission pages (structured-note filings) | none; one-time cost, cached |
| 2,434 earnings filings marked "no exhibit" (Golub, Kohl's, Toll, Synchrony…) | exhibit names without "ex99" (e.g. `gbdcfy2026q4epfinal.htm`, `earningsrelease3q26.htm`) | release-name fallback, then the filing's `-index.htm` Type column (EX-99.1). To retry: delete `data/cache/edgar_earnings/*.none` and re-run |
| Comerica (CMA) missing | acquired; gone from SEC `company_tickers.json` | known survivorship gap |
| FinBERT scores "NPLs were 0.40%, down 11 bp" as very negative | FinBERT reacts to credit words and misses the falling number | known limit; one reason credit tone is a poor lead; a direction rule (like `topics.direction`) or Haiku reads would help |

## 11. Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-20 | FinBERT for all model inputs and backtests; Haiku live only, display until ~8 quarters of record | an LLM reading old text has hindsight; switching scorers mid-series breaks fitted coefficients |
| 2026-12-20 | Districts weighted equally in Beige Book tone | Cleveland Fed (Filippou et al. 2024; Garciga & Mitchell 2025): the District average forecasts recessions better than the National Summary |
| 2026-12-20 | Dictionary hawk/dove, not FOMC-RoBERTa | gated, non-commercial licence |
| 2026-12-20 | No text score feeds a model yet | none passed the out-of-sample rule (§7) |
| 2026-12-20 | Earnings universe = fixed groups from the transcript plan, today's registrants | matches the work feed; survivorship bias disclosed |
| 2026-12-20 | `MACROBOT_LLM` switch and `MACROBOT_FINBERT_PATH` | work machines may forbid external APIs or block Hugging Face |

## 12. References

- Balke, N. & Petersen, D. (2002). "How Well Does the Beige Book Reflect Economic Activity?" *JMCB* 34(1).
- Filippou, I., Garciga, C., Mitchell, J. & Nguyen, M. T. (2024). "Regional Economic Sentiment…" Cleveland Fed Economic Commentary 2024-08.
- Garciga, C. & Mitchell, J. (2025). "Forecasting US Recessions in Real-Time Using Regional Economic Sentiment." Cleveland Fed Economic Commentary 2025-13.
- Araci, D. (2019). "FinBERT: Financial Sentiment Analysis with Pre-trained Language Models." arXiv:1908.10063.
- Apel, M. & Blix Grimaldi, M. (2012). "The Information Content of Central Bank Minutes." Sveriges Riksbank WP 261.
- Loughran, T. & McDonald, B. (2011). "When Is a Liability Not a Liability?" *Journal of Finance* 66(1).
- Shah, A., Paturi, S. & Chava, S. (2023). "Trillion Dollar Words." ACL 2023 (classifier not used; licence).
