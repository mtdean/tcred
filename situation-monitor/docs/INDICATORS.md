# Macro / Credit Leading Indicators — Research & Build Notes

A consolidated reference for the higher-level, predictive metrics layered on top of
the raw FRED/market feeds. Each entry gives the construction, the exact public data
source, update cadence, documented predictive value, and caveats. Verified May 2026.

**Legend** — Build status of each indicator in this repo:
- ✅ **live** — wired in (`tcred-data/src/tcreddata/indicators.py` or `tcred-data/config/data_sources.yaml`), pulling now
- 🔧 **roadmap** — researched and specced below, not yet wired
- ⚠️ **correction** — fixes a wrong series ID / formula / framing from the original notes

---

## Calculated fields — legend reference

> The dashboard charts a layer of **computed** series, not just raw data. Clicking a
> computed series name in a chart legend brings you here; genuine FRED series link to
> FRED instead. Each entry below gives the **data source**, the **calculation**, and
> **how to read it**. Deeper research, formulas, and citations are in the per-indicator
> sections further down.

### Recession-Risk Ensemble
- **Series:** `RECESSION_RISK_ENSEMBLE` (headline), `RECESSION_RISK_ENSEMBLE_EW` (equal-weight comparison line).
- **Data source:** the three component probabilities below (yield-curve probit, EBP probit, NTFS probit) + NBER recession dates (FRED `USREC`) used to fit the blend.
- **Calculation:** a meta-logit "stack" — a logistic regression of *recession within the next 12 months* on the three component probabilities, with non-negative weights, fit where all three exist (post-2015); falls back to a simple average where a component is missing (pre-2015). Output is a probability, %.
- **Interpretation:** one headline 0–100% chance of recession within ~12 months; higher = more risk. The stack down-weights models that have misfired (it tempers the 2022–23 yield-curve false alarm). The dashed equal-weight line shows how much the learned weighting changes the call.

### Yield-Curve Recession Probit
- **Series:** `NYFED_RECESSION_PROB`.
- **Data source:** FRED `T10Y3M` — the 10-year minus 3-month Treasury term spread.
- **Calculation:** the Estrella-Mishkin probit `P = Φ(−0.5333 − 0.6629 · spread)` applied to the monthly-average spread, in %.
- **Interpretation:** the classic yield-curve recession signal, 12 months ahead; rises as the curve flattens/inverts. Known to over-predict during the deep 2022–23 inversion — best read alongside the ensemble.

### Excess Bond Premium
- **Series:** `EBP`, `GZ_SPREAD`, `EBP_REC_PROB`.
- **Data source:** Federal Reserve FEDS Notes monthly CSV (Gilchrist-Zakrajšek).
- **Calculation:** `GZ_SPREAD` is a corporate-bond credit-spread index; `EBP` is the portion of that spread *not* explained by expected default (i.e. investor risk appetite); `EBP_REC_PROB` is the Fed's EBP-based 12-month recession probability, taken directly from the CSV.
- **Interpretation:** `EBP` > 0 = investors demanding more for credit risk than fundamentals justify (risk-off); < 0 = compressed risk premia (risk-on). The predictive power of credit spreads for downturns comes from the EBP component, not the raw spread.

### Near-Term Forward Spread
- **Series:** `NEAR_TERM_FWD_SPREAD`, `NTFS_REC_PROB`.
- **Data source:** Federal Reserve GSW Treasury yield-curve parameters (`feds200628.csv`).
- **Calculation:** the market-implied 3-month T-bill rate ~18 months out minus today's 3-month rate, derived from the Svensson curve. `NTFS_REC_PROB` is a logistic fit of 12-month-ahead NBER recession on that spread (1980+).
- **Interpretation:** the Fed staff's *preferred* curve measure — it captures expected near-term rate cuts. Negative = the market is pricing cuts = recession signal. Less distorted than 2s10s.

### Credit Impulse
- **Series:** `CREDIT_IMPULSE`.
- **Data source:** FRED `TCMDO` (total nonfinancial debt) and `GDP` (nominal).
- **Calculation:** the year-over-year change in the *annual flow* of new credit, as % of GDP: `[(C_t − C_{t−4}) − (C_{t−4} − C_{t−8})] / GDP_t × 100`.
- **Interpretation:** the *acceleration* of credit, which leads real-economy growth by ~9–12 months. Positive = credit accelerating (tailwind); negative = decelerating (headwind). Noisy quarter to quarter — read the trend.

### Consumer Financial Stress Index
- **Series:** `CFSI`.
- **Data source:** FRED Consumer DSR (`CDSP`), SLOOS credit-card tightening (`DRTSCLCC`, lagged 4 quarters), revolving credit (`REVOLSL`) deflated by CPI (`CPIAUCSL`), and the NY Fed 30+ delinquency transition flow (`HHDC_FLOW30_ALL`).
- **Calculation:** each input standardized (z-score) over ~2005+, combined via their first principal component, oriented so higher = more stress. Units are standard deviations.
- **Interpretation:** a single consumer-credit-stress needle. 0 = the ~2005-present average; +1 = one σ more stressed than average. The 2008–09 GFC peaks near +3σ.

### OFR Financial Stress Index
- **Series:** `OFR_FSI` plus category contributions `OFR_FSI_CREDIT / EQUITY / SAFE / FUNDING / VOL`.
- **Data source:** U.S. Office of Financial Research daily CSV (33 global market variables; not on FRED).
- **Calculation:** the published index; we ingest the headline and its five additive category contributions as-is.
- **Interpretation:** 0 = average financial stress; > 0 = stressed, < 0 = calm. Daily and global; tends to lead the real economy. The category lines show what's driving stress (credit, equity valuation, safe assets, funding, volatility).

### BIS Credit-to-GDP Gap
- **Series:** `BIS_CREDIT_GAP_US`.
- **Data source:** Bank for International Settlements (pre-computed), US private non-financial sector.
- **Calculation:** the private-credit-to-GDP ratio minus its long-run one-sided HP-filter trend, in percentage points; we ingest BIS's published gap.
- **Interpretation:** a slow, long-horizon banking-crisis early-warning gauge (the basis for the Basel III countercyclical capital buffer). > +10pp = elevated (credit boom); deeply negative (currently ~−12pp) = credit well below trend / post-GFC deleveraging, i.e. no boom risk. Signals years early — not a market-timing tool.

### Delinquency Transition Flows
- **Series:** `HHDC_FLOW30_*` (into 30+ days late) and `HHDC_FLOW90_*` (into 90+), by loan type (auto, credit card, mortgage, HELOC, student, other, all).
- **Data source:** NY Fed Household Debt & Credit Report (Consumer Credit Panel / Equifax), quarterly workbook.
- **Calculation:** the share of balances *transitioning into* 30+ / 90+ days delinquent each quarter, by loan type (published; we parse the workbook).
- **Interpretation:** the *flow* into delinquency, which turns before the *stock* delinquency and charge-off rates shown elsewhere. Rising flows = early deterioration; credit-card and auto are the consumer-stress canaries.

---

## Tier 1 — Academically validated, free via FRED / Fed

### 1. NY Fed Recession Probability (Estrella-Mishkin probit) ✅
- **What / lead:** P(NBER recession within 12 months) from the slope of the yield curve. The single most-cited one-variable recession model.
- **Formula:** `P = Φ(α + β · spread)`, spread = 10y−3m term spread (pp). We use the canonical **Estrella & Mishkin (1996)** coefficients **α = −0.5333, β = −0.6629**, applied to the **monthly average** of the daily spread.
- **Data:** FRED **`T10Y3M`** (the 10y−3m spread is more reliable than 2s10s here). The NY Fed's live model is re-estimated over 1959–2009 and published as [`allmonth.xls`](https://www.newyorkfed.org/medialibrary/media/research/capital_markets/allmonth.xls); the classic coefficients reproduce it closely without needing `.xls` parsing.
- **Cadence:** `T10Y3M` daily; we recompute monthly points on every FRED job.
- **Build:** `compute_nyfed_recession_probit()` → series **`NYFED_RECESSION_PROB`** (percent, to share an axis with FRED's `RECPROUSM156N`).
- **Caveats:** The 2022–23 inversion drove model probabilities very high without (so far) an NBER recession — QE/term-premium compression may have degraded the single-variable signal. Cross-check against the EBP probit (#11).
- **Cite:** Estrella & Mishkin (1996), NY Fed *Current Issues* 2(7); [NY Fed Yield Curve FAQ](https://www.newyorkfed.org/research/capital_markets/ycfaq).

### 2. Excess Bond Premium — Gilchrist-Zakrajšek ✅
- **What / lead:** The component of corporate credit spreads *not* explained by expected default — a measure of bond-market risk appetite. The predictive power of credit spreads for downturns is due **entirely** to the EBP, not the raw spread level.
- **Data:** Fed FEDS Note CSV — [`ebp_csv.csv`](https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv). Columns: `date, gz_spread, ebp, est_prob`. Coverage 1973→present. Confirmed latest (2026-04): ebp=−0.219, gz_spread=0.916, est_prob=0.135.
- **Cadence:** Monthly, after 10:00 a.m. on the **4th business day**; same URL overwritten in place.
- **Build:** `fetch_excess_bond_premium()` → **`EBP`**, **`GZ_SPREAD`** (raw units), **`EBP_REC_PROB`** (percent).
- **Caveats:** Staff research product, not an official release — subject to revision. Negative EBP (current) = compressed risk premia, not itself a recession signal.
- **Cite:** Gilchrist & Zakrajšek (2012) *AER* 102(4); [Favara, Gilchrist, Lewis & Zakrajšek FEDS Note (2016)](https://www.federalreserve.gov/econres/notes/feds-notes/recession-risk-and-the-excess-bond-premium-20160408.html).

### 3. Sahm Rule ✅
- **What / lead:** Triggers when the 3-month avg unemployment rate is **≥ 0.50 pp** above its prior-12-month low. More a recession *confirmer* (fires ~2–4 months after onset) than a leading indicator.
- **Data:** FRED **`SAHMREALTIME`** (real-time unemployment vintages — honest for backtests) and **`SAHMCURRENT`** (latest-revised data). Both currently ~0.13, well below trigger.
- **Build:** config (pure FRED).
- **Caveats:** Fired falsely in **July 2024** — post-pandemic labor-supply growth inflated unemployment for non-demand reasons. Pair with the SF Fed Labor Market Stress Indicator (#8), whose state-breadth did *not* confirm.
- **Cite:** Sahm (2019), Hamilton Project; [SF Fed, "Tracking Labor Market Stress" (2025)](https://www.frbsf.org/research-and-insights/publications/economic-letter/2025/08/tracking-labor-market-stress/).

### 4. SLOOS Net Tightening ✅ ⚠️
- **What / lead:** Net % of banks tightening standards. Lagged **4 quarters**, it leads the consumer delinquency curves — exactly the curves tracked in the deal dashboards.
- **⚠️ Series-ID corrections to the original notes:**
  - C&I → **`DRTSCILM`** (large/middle-market). `DRTSCLNC` is **not a valid ID**.
  - Credit card → **`DRTSCLCC`** (1996→present). `STDSCREDIT` **does not exist**.
  - Auto → **`STDSAUTO`** (valid, but only starts 2011-Q2).
- **Data:** FRED, quarterly, ~2 weeks after the relevant FOMC meeting.
- **Build:** config (`DRTSCILM` already present; added `DRTSCLCC`, `STDSAUTO`).
- **Underlying model:** Fed's [Predicting Credit Card Delinquency Rates (2025)](https://www.federalreserve.gov/econres/notes/feds-notes/predicting-credit-card-delinquency-rates-20250228.html) — OLS on prime rate, unemployment, real revolving credit, **SLOOS card tightening lagged 4Q (+0.64\*)**, nonprime balance share lagged 4Q. Adj. R² ≈ 0.97. The 4Q lag separates the causal effect of tightening from banks tightening *in reaction to* deterioration.

### 5. Household Debt Service Ratio ✅ ⚠️
- **What / lead:** Required debt payments as a share of disposable income; rising DSR mechanically constrains consumption and precedes delinquency.
- **Data:** FRED **`TDSP`** (total), **`CDSP`** (consumer ex-mortgage — watch this one), **`MDSP`** (mortgage). Quarterly, ~1-quarter+ lag.
- **⚠️ Methodology break:** From **2024-Q2**, the Board switched to a **credit-bureau (FRBNY/Equifax CCP) microdata** method that sums actual scheduled per-tradeline payments, *replacing* the old imputed series. Pre/post-2024Q2 vintages are not constructed identically — flag the splice; don't trend across it. `MDSP` is distorted by the locked-in sub-3% mortgage stock, so `CDSP` is the cleaner consumer-stress read.
- **Build:** config.
- **Cite:** [Introducing a Credit Bureau-Based Measure of U.S. Household Debt Service (2024)](https://www.federalreserve.gov/econres/notes/feds-notes/introducing-a-credit-bureau-based-measure-of-u-s-household-debt-service-20240904.html).

---

## Tier 2 — High practitioner value, partially free

### 6. Credit Impulse ✅ ⚠️
- **What / lead:** Change in the *flow* of new credit, scaled by GDP — the second derivative of the credit stock. Leads **GDP / real-economy momentum by ~9–12 months** (the well-documented claim). The "leads S&P 500 EPS by ~9–10 months" version is a sell-side heuristic, not peer-reviewed — treat as directional.
- **Formula:** `Δ(ΔCreditStock) / GDP`. ⚠️ The user's `TOTALSL` is a **consumer-only** proxy (no business/mortgage credit). For the economy-wide version use **`TCMDO`** (total nonfinancial debt); subtract government for a private-credit version.
- **Data:** FRED `TCMDO`, `BUSLOANS`, `TOTALSL`, `GDP`. Quarterly; Z.1 source ~10–11 weeks after quarter-end.
- **Caveats:** A second derivative — noisy; smooth with 6-month windows. Misleading during QE (idle liquidity not captured).
- **Cite:** Biggs/Mayer/Pick (Deutsche Bank, 2008); [ARP, "The Credit Impulse Explained"](https://www.arpinvestments.com/insights/the-credit-impulse-explained).
- **Build:** `compute_credit_impulse()` → series **`CREDIT_IMPULSE`** from `TCMDO`/`GDP`. Construction used: YoY change in the annual credit flow over nominal GDP — `[(C_t−C_{t−4})−(C_{t−4}−C_{t−8})]/GDP_t × 100` (the 1-year differencing damps the second-difference noise). Note the `TCMDO` ($mn) / `GDP` ($bn) unit conversion.

### 7. NY Fed Household Debt & Credit — Delinquency Transition Rates ✅
- **What / lead:** Share of balances *transitioning into* 30+/90+ delinquency by loan type — the **flow** version of the FRED charge-off stocks; flows lead stocks.
- **Data:** Excel workbook, pattern `https://www.newyorkfed.org/medialibrary/interactives/householdcredit/data/xls/hhd_c_report_{YYYYQ#}.xlsx`. The flow data lives on **Page 13 Data** (30+) and **Page 14 Data** (90+), columns AUTO/CC/MORTGAGE/HELOC/STUDENT/OTHER/Total, rows keyed `YY:Qn`. Server 403s bare fetchers — needs a browser UA.
- **Cadence:** Quarterly, ~6 weeks after quarter-end.
- **Build:** `data/hhdc.py::fetch_hhdc_transitions()` probes recent quarters for the newest workbook, parses both flow pages, and stores 14 series **`HHDC_FLOW{30,90}_{AUTO,CC,MORTGAGE,HELOC,STUDENT,OTHER,ALL}`** (category `delinquency_flow`, 2003Q1→present). Daily scheduler job + `POST /api/hhdc/refresh`. Requires `openpyxl`.

### 8. SF Fed Labor Market Stress Indicator (LMSI) 🔧 ⚠️
- **What / lead:** Solves the Sahm Rule's false-positive problem via **breadth across states**.
- **⚠️ Construction:** NOT a claims-to-labor-force ratio. It **counts states with "accelerating unemployment"** (a state-level Sahm rule: state UR ≥ 0.5 pp above its 12-month low). US has been in recession every time ≥ ~30 states qualified; the weekly version uses a Sahm-equivalent threshold near 0.2.
- **Data:** [frbsf.org LMSI](https://www.frbsf.org/research-and-insights/data-and-indicators/labor-market-stress-indicator/); downloadable [`.xlsx`](https://www.frbsf.org/wp-content/uploads/labor-market-stress-indicator-data.xlsx). No API. Weekly.
- **Cite:** Garimella, Jordà & Singh (2025), [SF Fed WP 2025-31](https://www.frbsf.org/wp-content/uploads/wp2025-31.pdf).

### 9. ABS New-Issue Spread Momentum ✅ (v2)
- **What / lead:** New-issue spreads on consumer/commercial ABS as a forward read on the risk premium — widening *subordinate* tranches flag stress before realized delinquencies. **No FRED series**; deal-level only.
- **Data:** the underwriter **pricing term sheet**, filed as an FWP on pricing day, carries a tranche table with a spread column (over interpolated swaps / SOFR). Ratings FWPs (filed earlier) have no spread column — the presence of a parseable spread table cleanly distinguishes the pricing sheet. The pricing sheet is reached via the deal **trust's** filing history (it doesn't name the deal, so it isn't directly text-searchable).
- **Build:** `data/abs_pricing.py` — full-text-searches EDGAR for ABS FWPs, discovers trust CIKs, enumerates each trust's FWPs, parses tranche tables with `pandas.read_html` (needs `lxml`), and stores per-tranche spreads in the `abs_pricing` table. Token-free regex parse; shares the EDGAR job cadence.
- **Coverage (v2):** `_segment()` now classifies six segments — **subprime_auto, prime_auto, equipment, credit_card, student_loan, floorplan** — matched most-specific-first off trust-name fragments (card: "credit card"/"card funding"/"master trust"/Synchrony/Comenity/Capital One COMET/Chase CHAIT; student: "student loan"/SLM/Navient/Nelnet/SoFi; floorplan: "floorplan"/"dealer floorplan"). Discovery keywords widened in both `_DEFAULT_KEYWORDS` and `config/data_sources.yaml` (`abs_pricing.discovery_keywords`). The same v1 trust-discovery + spread-table parse generalizes to revolving (card/floorplan master-trust) and student-loan shelves with no parser change.
- **Momentum (v2):** `get_abs_spread_momentum_deltas()` is the **true momentum signal**. Tranches collapse into three **seniority buckets** (`_seniority_bucket()`): *senior* = AAA / class A\*; *mezzanine* = AA/A / class B,C; *junior* = BBB & below / class D,E,F,N. Per **(segment, bucket)**, deals are time-ordered and the representative spread (widest-WAL tranche in the bucket) is differenced vs the **prior comparable deal**: `delta_bps` (widening +, tightening −), plus a **rolling z-score** of that delta over the segment+bucket's trailing delta history (needs ≥3 deltas). The original per-deal senior/subordinate series remains as `get_abs_spread_momentum()`.
- **API:** `GET /api/abs/pricing`, `GET /api/abs/spread-momentum`, **`GET /api/abs/spread-momentum/deltas`** (new), `POST /api/abs/pricing/refresh`.
- **Frontend:** ABS-page "New-Issue Spreads" panel now renders a momentum strip above the deals table — one chip per (segment, seniority) showing the latest Δbps **color-coded widening=red / tightening=green** (⚠ flag at |z|≥2), honoring the segment filter, alongside the existing per-tranche spread chips.
- *v1 validation: Carvana (subprime) C+155/D+190 vs CarMax (prime) C+95/D+130 — the risk-premium gap.*
- **Note:** also fixed a latent bug in the existing `edgar.py` — EDGAR FTS now 500s on `dateRange=custom`/`_source` params, so the ABS-filing monitor was silently returning nothing.

---

## Tier 3 — Constructible composites

### 10. Consumer Financial Stress Index (CFSI) ✅
- **What:** A single dashboard needle — the **first principal component** of four standardized quarterly consumer-stress inputs, each oriented so higher = more stress: `CDSP` (Consumer DSR) + `DRTSCLCC` SLOOS card tightening **lagged 4Q** + `HHDC_FLOW30_ALL` flow into 30+ delinquency (#7) + real revolving-credit growth (`REVOLSL`/`CPIAUCSL` YoY).
- **v2 (this build):**
  - **Longer history.** `CDSP`, `DRTSCLCC`, `REVOLSL`, `CPIAUCSL` are fetched **directly from FRED** with `observation_start="1999-01-01"` (not from the 2015-truncated `metrics` table); `HHDC_FLOW30_ALL` stays from `metrics` (back to 2003Q1). The aligned common window now spans **~2004Q1→present and includes the GFC**, so the z-score baseline reflects a full stress cycle. Falls back to the metrics table if `FRED_API_KEY` is missing.
  - **PCA weighting (default).** Instead of an equal-weight z-score average, each input is standardized (mean 0, sd 1), the 4×4 correlation matrix is eigendecomposed (`np.linalg.eigh`, numpy only), and the standardized data is projected onto the top eigenvector. The PC is sign-oriented (flipped if it anti-correlates with the DSR input) so higher = more stress, and rescaled to unit σ. Co-moving stress signals get more weight than idiosyncratic noise. Degrades gracefully to equal-weight if the PCA is degenerate.
- **Build:** `compute_cfsi()` → series **`CFSI`** (in σ; 0 = full-sample ~2004+ avg). Runs in the FRED job tail and is recomputed at the end of the HHDC job so new transition data flows in immediately.
- **Caveats:** z-scores normalized over the aligned ~2004+ window, so the GFC now anchors the high-stress end of the baseline. The frontier quarter is bound by the Consumer DSR's ~1–2 quarter publication lag. Note the missing Oct-2025 CPI (BLS shutdown) drops that one quarter's real-credit deflator.

### 11. NY Fed Recession Probability Enhanced (EBP + term spread) ✅
- **What / lead:** Probit on term spread + EBP (+ real funds rate). EBP carries most of the signal: **+50 bps EBP → +15 pp** recession prob vs. **−50 bps term spread → ~4 pp** — EBP ~4× more powerful at the 12-month horizon. Outperforms yield-curve-only.
- **Data:** Already provided as `est_prob` in the EBP CSV — **no separate regression needed**. Stored as **`EBP_REC_PROB`** (see #2). (Note: it's a single-equation probit with two key predictors, not literally a "bivariate probit.")
- **Cite:** [Updating the Recession Risk and the Excess Bond Premium (2016)](https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html).

---

## Expansion — additional validated public indicators

Discovered while going wide. Prioritized; all free.

### Yield curve
- **★ Near-Term Forward Spread (NTFS)** ✅ — Engstrom-Sharpe; the Fed's preferred recession-curve measure (18m-fwd 3m minus current 3m). A 1-SD (~80bp) drop adds ~35pp to 12-month recession prob; **dominates 2s10s** once included. **Built** via `compute_near_term_forward_spread()` → series **`NEAR_TERM_FWD_SPREAD`**, reconstructed from the Fed Board GSW Svensson params ([feds200628.csv](https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv)) — fully public, no sheet-scraping. Captures near-term policy expectations, a different concept from our term-spread probit.

### Financial conditions / systemic risk
- **★ Adjusted NFCI (`ANFCI`)** ✅ — financial conditions *relative to the economy* (the leading variant of NFCI). Weekly. **Live.**
- **OFR Financial Stress Index** ✅ — daily, 33 global variables; documented to Granger-lead the CFNAI. **Built** via `fetch_ofr_fsi()` → `OFR_FSI` headline + 5 category contributions (`OFR_FSI_{CREDIT,EQUITY,SAFE,FUNDING,VOL}`), from the OFR [CSV](https://www.financialresearch.gov/financial-stress-index/data/fsi.csv) (back to 2000). Frontend: Macro-page "OFR Financial Stress Index" panel. Not on FRED.
- **`STLFSI4`** ✅ (already configured) — SOFR-based; already embeds the modern TED-spread successor.
- **`NFCI`** ✅ (already configured); sub-indices `NFCICREDIT`/`NFCILEVERAGE`/`NFCIRISK` 🔧 available.

### Liquidity / funding stress 🔧
- Commercial paper spread: `RIFSPPNA2P2D30NB` (A2/P2 30d) minus `CPN3M` (AA), or `CPFF`. Daily.
- SOFR-based funding stress: `SOFR90DAYAVG` − `DTB3`. Plumbing: `WRESBAL` (reserves), `RRPONTSYD` (RRP).

### Leading composites
- **`CFNAI` / `CFNAIMA3`** ✅ (already configured) — actionable rule: **CFNAI-MA3 < −0.70** after an expansion signals rising recession risk. Free LEI substitute.
- **★ Weekly Economic Index (`WEI`)** ✅ — Lewis-Mertens-Stock weekly GDP-equivalent nowcast. **Live.** (Coincident/nowcast, not a 6–12mo lead.)
- **ADS Business Conditions Index** 🔧 — Philly Fed, ~8×/month. *Coincident, not leading* — for confirmation only. Not on FRED.

### Labor leads
- **★ Temp Help Employment (`TEMPHELPS`)** ✅ — firms cut temps before permanent staff; classic early-cycle roll-over. Interpret YoY (secular downtrend). **Live.**
- **★ JOLTS Quits Rate (`JTSQUR`)** ✅ — worker-confidence read; falling quits leads labor deterioration. **Live.** Companions: `JTSJOL` (openings), `JTSLDR` (layoffs); V/U = `JTSJOL`/`UNEMPLOY`.
- **Continuing claims (`CCSA`)** 🔧 — trough leads recession starts by ~3–20 months (avg ~11). Plus `IC4WSA`.
- **Avg weekly hours mfg (`AWHMAN`)** 🔧 — hours cut before headcount; LEI component.

### Credit / consumer / money 🔧
- **Real M2 (`M2REAL`)** — YoY contraction is rare and historically tied to severe stress (use as confirmation; velocity instability post-2008).
- C&I / consumer credit growth: `BUSLOANS`, `REVOLSL` (volumes follow SLOOS standards).

### Housing
- **★ Building Permits (`PERMIT`)** ✅ — one of the strongest single recession predictors; LEI component; rate-sensitive. **Live.** Single-family `PERMIT1` 🔧.
- **NAHB HMI** 🔧 — builder confidence leads permits 1–3 months (redistribution restricted; check FRED availability).

### Inflation regime
- **`T5YIFR`** ✅, **`T5YIE`** ✅ (already configured). **Cleveland Fed expectations** (`EXPINF1YR`/`5YR`/`10YR`) 🔧 — cleaner than raw breakevens.

### Corporate stress
- **`BAMLH0A0HYM2`** ✅ (HY OAS, configured). Add **CCC-minus-BB** (`BAMLH0A3HYC` − BB) as a distress-concentration gauge 🔧. Prefer rate-of-change over absolute thresholds (QE-distorted).

### Long-horizon systemic (years ahead)
- **★ BIS Credit-to-GDP Gap (Borio-Drehmann)** ✅ — best early-warning indicator at 2–5yr horizons; basis for Basel III countercyclical buffers. `(Credit/GDP) − one-sided HP trend (λ=400k)`; >~10pp = elevated. **Built** via `fetch_bis_credit_gap()` → `BIS_CREDIT_GAP_US`, ingesting BIS's *pre-computed* gap (series `Q:US:P:A:C`) from the [data-portal bulk CSV](https://data.bis.org/static/bulk/WS_CREDIT_GAP_csv_col.zip), back to 1957. Currently **−12.1pp** (US credit well below trend — the post-GFC deleveraging signature, no boom risk). Frontend: Macro-page "BIS Credit-to-GDP Gap" panel. Signals "too early"; HP end-point instability — a slow vulnerability gauge, not a timer. Pairs with Credit Impulse (#6).
- **BIS total private DSR** 🔧 — dominates the credit gap at 1–2yr horizons for crisis prediction.

---

## What's wired now (this build)

**Computed / ingested** (`backend/data/indicators.py`, run at the tail of the FRED job; also `POST /api/indicators/refresh`):
`NYFED_RECESSION_PROB`, `EBP`, `GZ_SPREAD`, `EBP_REC_PROB`, `NEAR_TERM_FWD_SPREAD` (1980→), `CREDIT_IMPULSE`, `CFSI`, `OFR_FSI` (+5 categories), `BIS_CREDIT_GAP_US`, `NTFS_REC_PROB`, `RECESSION_RISK_ENSEMBLE` (stacked), `RECESSION_RISK_ENSEMBLE_EW` (equal-weight), `USREC`.

**Recession-risk ensemble** (the headline gauge): a **stacked (meta-logit) blend** of three 12-mo recession-probability models — the NY Fed yield-curve probit (`NYFED_RECESSION_PROB`), the EBP probit (`EBP_REC_PROB`), and a Near-Term Forward Spread logit *fit here* against forward-12-month NBER recessions (`USREC`) over 1980–present (≈5 cycles, ~557 obs, stored as `NTFS_REC_PROB`).

- **Weighting (v2).** Instead of an equal-weight mean, the headline is a logistic regression (`_fit_logit`) of forward-12-month NBER recession (`USREC`, fetched/cached as `_fit_ntfs_recession_prob` does) on the **three component probabilities** (as fractions 0–1), over the months where all three exist; the fitted model's prediction is `RECESSION_RISK_ENSEMBLE`. This learns a performance weight per model rather than assuming each is equally informative.
- **Non-negative slopes.** The stack is fit with a projected-Newton **non-negativity constraint** on the three slope coefficients (intercept free): a blended recession probability must be monotone non-decreasing in each component probability, so a negative weight (the symptom of overfitting one false-positive episode) is disallowed. This is the standard forecast-combination guard. Consequence on the current sample: NTFS carries the largest weight, the EBP probit (academically strongest) retains a solidly positive weight (**~+0.94** on the logit scale, *not* down-weighted to zero), and the yield-curve probit clamps to **~0** — economically sensible, because `NYFED_RECESSION_PROB` only exists in the DB from 2015 (its `T10Y3M` input starts then), so over the aligned all-three window it adds nothing beyond NTFS (itself a curve measure) and was the source of the 2022–23 false positive. The stored fitted coefficients are logged on each run.
- **Missing components & fallback.** For months missing a stack feature — notably pre-2015, where `NYFED_RECESSION_PROB` doesn't exist (so the GFC is scored on EBP+NTFS only) — the headline falls back to the **equal-weight mean** of whatever components are present (the v1 behaviour). If the stack as a whole can't be fit — too few aligned obs (`<60`), too few of either target class (`<8`), a singular fit, or all slopes clamping to ~0 — the entire series falls back to equal-weight, exactly as the NTFS probit falls back to its probit guard. The plain equal-weight mean is also stored alongside as **`RECESSION_RISK_ENSEMBLE_EW`** for transparency / comparison.
- **Values.** `RECESSION_RISK_ENSEMBLE` reads ~41% / 36% at 2007-12 / 2009-06 (equal-weight fallback, NYFED absent pre-2015), ~37% at 2019-08 and ~32% at 2023-06 (stacked — note the stack keeps 2023 sane where a naive curve-led model would spike), and ~19% latest.
- **Recession shading (frontend).** The Macro-page "Recession Risk — Ensemble" panel draws the stacked ensemble bold over its components and the equal-weight series, with subtle gray **NBER recession bands** behind the lines. The bands are derived from the `USREC` 0/1 monthly flag (`getFredHistory('USREC')` → `useRecessionIntervals`, which collapses runs of 1s into `[start, end]` spans) and drawn as recharts `<ReferenceArea>` via an optional `shadedIntervals` prop threaded `MultiLineChart` ← `FredSeriesPanel`; the prop is left undefined elsewhere so other panels are unaffected. Intervals are clipped to the visible range so band endpoints stay on the rendered x-domain.

**NY Fed HHDC ingest** (`backend/data/hhdc.py`, daily job + `POST /api/hhdc/refresh`):
14 `HHDC_FLOW{30,90}_{loan}` transition-rate series.

**ABS new-issue spread tracker** (`backend/data/abs_pricing.py`, shares the EDGAR job + `POST /api/abs/pricing/refresh`):
per-tranche spreads in the `abs_pricing` table, segment-tagged across six segments (subprime/prime auto, equipment, credit card, student loan, floorplan). `GET /api/abs/pricing`, `GET /api/abs/spread-momentum`, `GET /api/abs/spread-momentum/deltas` (per segment+seniority momentum Δ vs prior deal, with rolling z-score).

**New FRED series** (`tcred-data/config/data_sources.yaml`):
`T10Y3M`, `SAHMREALTIME`, `SAHMCURRENT`, `DRTSCLCC`, `STDSAUTO`, `TDSP`, `CDSP`, `MDSP`, `ANFCI`, `WEI`, `TEMPHELPS`, `JTSQUR`, `PERMIT`, `TCMDO`, `GDP`.

All surface through the existing `GET /api/fred/latest` and `GET /api/fred/history/{series_id}` endpoints (categories `recession_risk`, `delinquency_flow`, `credit`).

**Frontend** (`MacroPage` → `DashboardPanels.tsx`): Recession Probability panel overlays all three 12-mo probits; new Consumer Stress (CFSI), Sahm Rule, Near-Term Forward Spread, Credit Impulse, and Flow-into-Delinquency panels.

**corp-credit series** (`tcred-data/plugins/corpcredit.py`, from the sibling `../corp-credit` warehouse; definitions live in corp-credit's `src/corpcredit/models/tcred_export.py`):
- `CC_BDC_NONACCRUAL_REPORTED` / `_FLAGGED` — BDC non-accruals as % of fair value (SEC BDC financial-statement data sets), quarterly.
- `CC_BDC_DEFAULT_HARD` / `_FLAGGED` — BDC hard-default rate, % / yr: HARD is implied by the non-accrual share the BDCs report (trailing 4Q); FLAGGED is the rate from position-level XBRL non-accrual flags, kept as a diagnostic — flag coverage rose from ~10 % to ~100 % of reported non-accruals in 2025H2-2026, so its 2026 jump is a disclosure change, not stress (corrected 2026-12-20).
- `CC_FJC_CH11`, `CC_FJC_CH11_GE10M`, `CC_FJC_CH7` — business bankruptcy filings per month (Federal Judicial Center IDB).
- `CC_WARN_NOTICES` — WARN layoff notices per month, ~40 states (Big Local News).
- `CC_SNC_CRITICIZED` / `_CLASSIFIED` — Shared National Credit review, % of commitments (annual).
- `CC_Z1_*` — Fed Z.1 holders of corporate loans (CLOs, finance companies, other financials), USD bn.
- `CC_Z_DEFAULT_IMPLIED`, `CC_Z_BLEND`, `CC_Z_PRIVATE`, `CC_Z_MM` — the credit-cycle factor (Vasicek systematic Z, negative = stress). DEFAULT_IMPLIED inverts bank C&I charge-offs; BLEND adds SLOOS, spreads, NFCI, fund and SBA indicators; PRIVATE inverts the BDCs' reported non-accrual share (since 2026-12-20; trailing 4Q because 10-K quarters disclose more); MM = mean(BLEND, PRIVATE), the factor corp-credit's `current_mm` scenario starts from. 2026Q3: BLEND ≈ 0.0, PRIVATE ≈ −1.1, MM ≈ −0.5.
- `CC_COV_LITE_SHARE` — share of EDGAR-filed credit agreements that are covenant-lite (public borrowers, annual).
Scorecards: Leveraged — `CC_BDC_NONACCRUAL_REPORTED`, `CC_FJC_CH11_GE10M`, `CC_Z_BLEND`, `CC_BDC_DEFAULT_HARD`, `CC_Z_MM`; SMB — `CC_FJC_CH7`, `CC_WARN_NOTICES`.

## Suggested next builds (in order)
1. ~~**CFSI v2** — extend the component history pre-2015 (longer FRED fetch window) so the z-score baseline spans the GFC; consider a PCA weighting instead of equal-weight.~~ **Done** — `compute_cfsi()` now fetches its FRED components from 1999 (common window ~2004+, GFC included) and weights them by the first principal component (numpy `eigh`).
2. **ABS spread momentum v2** — a spread-vs-prior-quarter delta per segment/seniority (a true momentum z-score), and widen coverage to credit-card/student/equipment shelves. The `get_abs_spread_momentum()` series is the starting point.
3. **Ensemble v2** ✅ — done: meta-logit stacked (performance-weighted, non-negative-slope) blend replaces the equal-weight mean as the headline `RECESSION_RISK_ENSEMBLE`; equal-weight kept as `RECESSION_RISK_ENSEMBLE_EW`; NBER (`USREC`) recession shading added to the chart. *Next:* extend `NYFED_RECESSION_PROB` history pre-2015 (longer `T10Y3M` fetch) so the stack can actually learn a curve-probit weight across the GFC instead of clamping it to ~0 on the post-2015-only window.
