# corp-credit: design

Loan-level corporate credit for an ABF book: single-name middle-market / direct-lending loans,
broadly syndicated loans (BSL) held directly or as CLO collateral, with grounded Monte Carlo on
PD / EAD / LGD / migration / prepayment and the return and loss distributions that fall out.
Sibling of `ogdata` (same pipeline skeleton) and consumer of `risk-tools` (hazard curves,
Vasicek overlay, calibration harness), `macrobot` (macro scenarios, default-cycle and C&I
charge-off satellites) and `ccflows` (CLO waterfalls).

## 1. The data reality (read first)

The corporate analogue of "Texas is lease-level": **almost no US corporate loan performance is
public at the loan level.** What exists, in decreasing order of usefulness:

| tier | what | grain | where it lands |
|---|---|---|---|
| A | The desk's own tapes (loans, marks, covenants, financials) | loan × month | `loans`, `loan_observations` via a user SchemaMap, never committed |
| B | Fund holdings: BDC schedules of investments (XBRL, quarterly) and N-PORT (monthly) for loan funds / CLO ETFs | loan × holder × date, with fair value, cost, par, coupon, PIK / non-accrual flags | `loans`, `loan_observations` |
| C | SBA 7(a) / 504 FOIA tapes: ~2m small-business loans 1991+, status, charge-off date and amount | loan | `loans`, `credit_events` |
| D | Rating histories (Rule 17g-7 XBRL), agency default / transition / recovery studies, Basel and literature parameters | obligor × date; reference tables | `ratings`, `reference_tables` |
| E | Bank C&I aggregates (FRED, FDIC/FFIEC, SNC), index default and distress rates, bankruptcy counts, SLOOS, spreads, macro | series | `bank_quarter`, `macro_series` |

Tier B is the backbone for *observed* loan-level behaviour in private credit: the mark path, the
move to non-accrual, PIK toggles, restructurings, and co-movement across sectors and sponsors are
all visible for thousands of loans across ~125 BDCs and dozens of loan funds. Tier C is the only
large public tape with realised losses at the loan level and gives PD/LGD by industry, geography
and vintage through three cycles, with the obvious caveat that SBA borrowers are smaller and
government-guaranteed. Tiers D and E anchor levels and cycles.

The exact verified catalogue, URLs, formats and dead ends is `docs/sources.md`.

## 2. Pipeline layer

Identical shape to `ogdata`: `Source.fetch()` → raw files under `data/raw/<source>/` with an
ETag/sha256 manifest; `Source.transform()` → canonical Parquet under
`data/parquet/<table>/source=<source>/`; DuckDB views union by name; `corpcredit update` is
incremental and nightly. Canonical tables in `schema.py`:

* `loans` facility master · `loan_observations` loan × as-of balances / marks / status ·
  `credit_events` defaults, bankruptcies, charge-offs, amendments, payoffs ·
  `ratings` agency and internal rating histories · `bank_quarter` call-report metrics ·
  `reference_tables` published transition / default / recovery / correlation / CCF tables ·
  `macro_series` long-format series.
* Derived views: `macro_latest`, `loan_latest`, `rating_latest`; model outputs under
  `data/parquet/models/` get a view each.

## 3. Modeling layer (`corpcredit.models`)

### 3.1 Tape

A JSON tape (`tape.json`, JSON schema in `docs/tape.schema.json`) is the unit of work: one record
per facility with terms (type, lien, par, funded, spread, floor, PIK, maturity, call schedule,
amortisation), borrower attributes (industry, country, size, sponsor, EBITDA, leverage, coverage,
LTV where asset-backed), a rating or internal grade, and optional user overrides (PD, LGD, CCF,
correlation group). Tier B holdings can be exported into the same tape format, so a BDC's whole
book or a competitor's can be run through the same engine.

### 3.2 Per-loan risk inputs

| component | default method | grounding | overrides |
|---|---|---|---|
| **PD term structure (TTC)** | rating → agency cumulative default curve (Moody's/S&P, speculative-grade universe); unrated middle market → grade implied by a logistic / Altman Z''-style score on leverage, coverage, size, industry, fitted on SBA + BDC event data and mapped to the same curves | `reference_tables` cum_default; backtest in §4 | user PD, internal grade map |
| **PIT conditioning** | Vasicek one-factor: PIT hazard = Φ((Φ⁻¹(TTC) − √ρ·Z)/√(1−ρ)) with Z the systematic state | ρ per §3.3; Z nowcast from BDC non-accrual / C&I charge-off / HY default history and forecast from macrobot `default_cycle` | scenario Z path |
| **Default definition** | two definitions (2026-12-19). Middle-market PD anchors are **broad** (hard + bad PIK, as the private-credit indices count them); each simulated MM default is **hard** (non-accrual / bankruptcy / payment default / DE: full LGD draw) with p = 0.55, else **soft** (bad PIK that never turns hard: LGD × 0.38). Output reports both rates. Good PIK (marked ≥ 90) stays performing with hazard × 2. Other segments: all defaults hard. `--all-defaults-hard` switches the split off | `corpcredit pik` on BDC positions 2022–26: hard 2.1 %/yr, broad 3.7 %/yr (bad PIK = PIK marked < 90; 3.2 / 4.5 % at 85 / 95); 14 % of bad-PIK onsets go non-accrual in 8 quarters; soft mark loss 17 pts vs 44 at a hard flag | `params.PIK_SPLIT`, `PIK_GOOD_PD_MULT` |
| **Mark × PIK (middle market)** | a middle-market loan with a mark gets its 1-year PD scaled by a mark-bucket × PIK multiplier (par cash 0.30 … 70–80 PIK 16), fading to 1 over 24 months; replaces the BSL price floor and the flat good-PIK × 2 for those loans | `corpcredit backtest` on 141k BDC position-quarters: AUC 0.685 → 0.771; stable fit 2021–23 vs test 2024–25 | `params.MM_MARK_PD_MULT` |
| **Migration** | 1-year TTC transition matrix → monthly generator; CreditMetrics thresholds on the same latent variable as default | agency transition matrices; checked against 17g-7 histories | user matrix |
| **EAD** | funded + CCF × undrawn for revolvers / DDTL, CCF rising with downgrade; PIK accretes at contractual rate while performing; amortisation per schedule | Araten-Jacobs / Jacobs OCC CCF studies; BDC utilisation data | user CCF |
| **LGD** | beta by lien × facility type × asset-heaviness, mean shifted down with the systematic factor (Frye / downturn LGD); recovery paid after a workout lag | Moody's ultimate recovery summaries, agency studies; middle-market haircut vs BSL from Cliffwater / KBRA / academic BDC evidence; SBA loss severities by industry | user LGD, user lag |
| **Prepayment** | hazard rising with refi incentive (loan spread − market spread for its rating/sector) once past non-call; par (+ premium) on prepay | spread curves from `macro_series` and Tier B marks | user CPR |
| **Coupon** | SOFR path + spread, floored, plus PIK | SOFR from macrobot forward curve / scenario | flat deck |

### 3.3 Dependence (the diversification answer)

Multi-factor Gaussian copula on the latent asset return: `A_i = √ρ_i·(w_m·M + w_ind·F_ind(i) + w_cty·F_cty(i)) + √(1−ρ_i)·ε_i`, with an optional Student-t mixing variable for tail dependence and an explicit **sponsor / borrower-group factor** so several loans to one platform or sponsor move together. Asset correlation defaults from the Basel corporate formula with the SME size adjustment (≈12–24%, lower for small firms) and the published middle-market estimates in `docs/sources.md`; recalibrated against observed co-movement of BDC non-accrual rates by sector and the dispersion of annual default rates in the agency studies (a one-factor model with ρ reproduces the historical std-dev of the annual speculative-grade default rate, which is the standard sanity check).

Outputs: loss distribution (EL, UL, VaR/ES at 95/99/99.9), **per-loan risk contributions** (ES allocation by Euler), effective number of names, HHI by borrower / industry / sponsor, and the marginal change in portfolio ES from adding or removing a loan. That is the single number the desk needs when sizing a new name.

### 3.4 Simulation engine

`simulate(tape, scenario, sims, seed)` vectorised over paths × loans × months (numpy; chunked so 5,000 paths × 500 loans × 120 months fits in memory):

1. Draw systematic factor paths (M_t with persistence, industry / country / sponsor factors) or take a scenario's deterministic Z path and draw idiosyncratics around it.
2. Each month, for each performing loan: migration / default by thresholds; prepayment by hazard; EAD update; coupon cash flow.
3. On default: EAD × LGD draw loss, recovery cash after lag.
4. Mark-to-market path: price from the loan's current rating and the scenario's spread curve (BSL) or held-at-cost with impairment on migration (private credit), user-selectable.
5. Aggregate: cash flows per path → IRR / NPV / total return, cumulative loss curve, default timing, worst-month drawdown; per-loan statistics; per-path portfolio loss for the dependence metrics.

Importance sampling on the systematic factor (Glasserman-Li) is a planned flag for 99.9 % tails.

### 3.5 Scenarios and trend forecasting

* **Scenario grid**: base / adverse / severely adverse Z paths calibrated so that the implied speculative-grade default rate hits the historical peaks (≈10–12 % annual in 1991, 2001–02, 2009) — same "grounded" framing as the oil deck. Macro scenarios from `macrobot` (unemployment, spreads, SOFR) map to Z through the fitted satellite (C&I charge-off change ~ Δu + SLOOS, already in `abf_collateral`) and the HY default-cycle model.
* **Trend view**: a nowcast of Z_t from the latest BDC non-accrual / PIK / mark data, C&I delinquency, SLOOS, distress ratio and bankruptcy counts, with its forecast path and bands; the same leading-indicator panel the oil dashboard uses, for credit.
* **Vintage / sector trends** from Tier B: non-accrual and mark-down rates by origination year, sector and sponsor over time.

## 4. Grounding: what "calibrated" means here

Every default parameter carries a source and an edition in `reference_tables`; nothing is a bare
constant. Tests that must pass before a parameter set is "blessed":

1. **Default-rate coverage**: the simulated 1-year default rate distribution by rating band, run on
   the historical universe composition, must contain the realised agency annual default rates
   1981–2024 inside the P5–P95 band at the stated frequency (one-factor ρ is fitted here).
2. **Loan-level discrimination**: the unrated-borrower PD score must reach an out-of-time AUC
   target on SBA 7(a) charge-offs and on BDC moves to non-accrual, with calibration-in-the-large
   within tolerance by industry and vintage.
3. **Severity**: the LGD distribution by lien must match the published means and standard
   deviations, and SBA loss-given-charge-off by industry must fall inside the simulated range.
4. **Tier B backtest**: predicted vs realised non-accrual rate by sector × quarter across the BDC
   panel (the same calibration-harness pattern as `risk-tools`).
5. **Scenario sanity**: severely adverse reproduces 2009-level default and C&I charge-off peaks.

### Results so far (2026-11-20, `corpcredit calibrate` and `corpcredit nowcast`)

* **Asset correlation.** SBA 7(a) 1991–2018 implies a one-factor ρ of 0.055 (lifetime rates by vintage) to 0.061 (calendar-year hazard); the FDIC aggregate C&I charge-off series implies ~0.08. Both sit below the Basel SME value (0.107) and the segment default for small business is now 0.07. S&P's 1981–2024 annual default-rate dispersion implies 0.14–0.19 for BBB–BB and 0.17 for B, which is what the `bsl` default (0.22 blended with Basel, market-factor weight 0.95, AR(1) φ 0.9) reproduces in `tests/test_engine.py`.
* **Loan-level discrimination.** An out-of-time logistic PD on SBA 7(a) (train vintages 1995–2015, test 2016–2019, 5-year charge-off) gets AUC 0.81 / 0.76 with monotone deciles (0.1 % → 13 %). Calibration-in-the-large is off by design: it predicts 7 % against 4 % realised because the training window contains 2005–2008 and the test window is a benign cycle — exactly the vintage effect the systematic factor is meant to carry, not the score. Time is a factor, not an explainer (desk stance), so no year dummies.
* **Severity.** SBA loss-given-charge-off runs 63–81 % by charge-off year (81 % in 2009), with only 2 % near-full recoveries and 21 % total losses: the small-business LGD mixture is now mean 0.70, sd 0.22, p_full 0.02.
* **Observed BSL transitions (N-PORT).** Among performing loan-fund holdings, the quarterly rate of new default / arrears flags was ~1 % per quarter in 2020 (≈4 % annualised), 0.1–0.2 % in 2021–22, 0.3 % in 2023–24 and 0.6–1.3 % in 2025H2–2026 (2.5–5 % annualised), with mean price at first flag 40–65 — consistent with the Fitch / LCD leveraged-loan default rates (3.8–5 %) and Moody's first-lien trading recoveries (~60). `corpcredit calibrate` prints it; the dashboard charts it.
* **Default rates by characteristic** (`corpcredit distributions`, report in `reports/distributions.html`). SBA 7(a) 5-year charge-off 9.6 % overall (1.28M loans, 1995–2019 vintages): retail 13.4 %, real estate 12.8 %, information 12.6 %, transportation 12.1 % vs manufacturing 7.5 %, health care 4.7 %, agriculture 3.4 %; by size <$50k 14.9 % → $2–5m 0.6 %; by term ≤3y 20.6 % → >15y 1.3 % (collateral). The engine now anchors an unrated small-business loan's 5-year PD on base × industry × size from these tables. N-PORT loan funds 2020–26 (260k loan-quarters, 1.6 % annualised): by prior price ≥97 0.3 %, 90–97 0.8 %, 80–90 2.7 %, 70–80 8.2 %, <70 18.7 % — the strongest point-in-time signal available, now a decaying PD floor whenever a tape price is below 97; by spread over SOFR it is U-shaped (<250 and >800 bps ~2–3 %, 250–600 ~1 %), and ETF vs interval fund makes no difference. BDC latest quarter: 4.9 % of marked debt holdings are non-accrual or below 80; PIK names 6.3 % vs 4.7 % cash-pay.
* **Default rates by leverage and coverage (public companies).** XBRL frames fundamentals (129k company-years, 16k companies, FY2009–2025) joined to 8-K Item 1.03 bankruptcies by CIK: 24-month bankruptcy rate 1.48 % over 66,645 company-years with assets > $50m (FY2009–2023). Monotone in both ratios — debt/EBITDA 0–2x 0.2 %, 2–3x 0.4 %, 3–4x 0.6 %, 4–5x 0.9 %, 5–6x 1.1 %, 6–8x 1.7 %, >8x 3.8 %, negative EBITDA 3.7 %; EBITDA/interest >5x 0.2 %, 3–5x 0.7 %, 2–3x 1.3 %, 1.5–2x 2.7 %, 1–1.5x 3.7 %, 0–1x 5.6 %; size $50–250m 1.7 % down to >$25bn 0.4 %. By SIC-2 industry (13.3k filers coded via the financial statement data sets): oil & gas extraction 8.4 %, apparel stores 4.2 %, communications 2.4 %, water transport 2.3 %, health services 2.1 % down to primary metals 0.4 %, hotels 0.2 %, banks 0.2 %, securities 0.1 %. Bankruptcy-only, so grossed up ×2.5 for distressed exchanges and out-of-court restructurings (50–65 % of rated defaults in 2024–25). The engine combines the two marginals by geometric mean (the product overshoots the observed leverage × coverage grid cells because the ratios are correlated) for the *shape* of an unrated borrower's PD across leverage and coverage, and sets the *level* per segment: a typical sponsored middle-market profile (5x leverage, 2x coverage) is pinned to 4.5 % a year (Moody's credit-estimate issuers 4.0–5.8 %, KBRA 3.5 %, Fitch PCDR 5–6 %), BSL to 3.5 % (S&P speculative-grade average), large corporates to the public tables × 2.5 with no rescale. Public-company bankruptcy rates alone, even grossed up, would put a 5x / 2x private borrower near 1.2 % a year, which the private-credit indices contradict. The nearest letter curve supplies the term structure. Resulting middle-market ladder: 2.5x / 5x coverage 1.5 %, 4x / 3x 2.5 %, 5x / 2x 4.5 %, 6x / 1.8x 5.0 %, 7.5x / 1.4x 7.3 %, 9x / 0.9x 13.4 % a year. The leverage × coverage grid is in `reference_tables` (`pd_annualised_by_leverage_coverage`).
* **Seasoning.** SBA hazard by year on book relative to the life mean: 0.04, 0.59, 1.16, 1.45, 1.41, 1.23, 1.11, 1.03 — peak in year 3; payoff hazard rises with age. Applied to the small-business segment (agency cohort curves already embed seasoning for rated names).
* **Distribution shapes.** SBA loss-given-charge-off (n = 219k): mean 0.73, sd 0.26, a J-shaped beta (a 1.45, b 0.53) fits and a three-component mixture adds only +0.014 log-lik per observation — so the engine's moment-matched beta is right for small business and the mixture weight is 1 %. N-PORT price at first flag (n = 1,096): mean 0.53, sd 0.37, bimodal (technical arrears near par vs true defaults at 20–40) — keep the literature first-lien assumptions for BSL and treat arrears flags separately. Default-implied systematic factor (166 quarters): skew −0.21, excess kurtosis −1.05, Student-t df → ∞, AR(1) 0.96 quarterly: the Gaussian one-factor with high persistence is adequate; fat tails in portfolio loss come from correlation and LGD, not from the factor's marginal shape. (`--t-df` remains available as a stress variant.)
* **Systematic factor history** (default-implied from C&I charge-offs, ρ 0.15): 1991 −1.2, 2001 −1.2, 2009Q2 −1.6, 2020Q2 −0.5 (the pandemic never reached bank C&I charge-offs), 2026Q3 about +0.2. The indicator composite (SLOOS, delinquency, Baa spread, NFCI, N-PORT stress and price<90 shares, BDC PIK, SBA charge-off counts) is scaled to that series over their overlap. Scenario `current` starts from the latest reading.

## 5. Productionization plan

Status 2026-11-20: Phase 0 and most of Phase 1 and 2 are built — connectors for N-PORT, BDC, SBA, FDIC, FRED, NRSRO Exhibit 1 and the hand-keyed anchors; the engine (§3) with the six grounding tests in `tests/test_engine.py`; the HTML report. Open: §4 tests 2–4 against the loaded SBA / BDC / N-PORT panels, the Z nowcast, importance sampling, the dashboard, and everything in `docs/HANDOFF.md`.

Phase 0 (done): repo skeleton, canonical schema, FRED connector, design, source scan.

Phase 1 — data, in order of value per hour:
1. BDC XBRL schedules of investments → `loans` / `loan_observations` (reuse the situation-monitor extraction, land it here as a source).
2. N-PORT bulk data sets → monthly loan marks for loan mutual funds / ETFs / CLO ETFs.
3. SBA 7(a) + 504 FOIA tapes → `loans` / `credit_events`.
4. Agency study tables (transition, cumulative default, recovery) hand-keyed from the free PDFs into `reference_tables` with edition stamps; Rule 17g-7 rating histories → `ratings`.
5. FDIC BankFind C&I metrics by bank → `bank_quarter`; SNC, bankruptcy counts, index default rates → `macro_series`.

Phase 2 — models: tape schema and loader; PD/LGD/EAD defaults from `reference_tables`;
copula + simulation engine; loss and return distributions; risk contributions; HTML report (fan
charts for cumulative loss and NAV, loss histogram with VaR/ES, contribution bars, sector /
sponsor concentration, scenario grid, tornado) in the same style as `ogdata forecast --html`.

Phase 3 — grounding: the five tests in §4 as `pytest` + a `corpcredit calibrate` command that
fits ρ, the unrated PD score and the LGD betas and writes a blessed parameter set with its
scorecard.

Phase 4 — trends and surfaces: Z nowcast + forecast, vintage / sector trend tables, a
`corpcredit dashboard` monitor page, JSON endpoints for TCRED, nightly launchd job.

## 6. Open questions for the desk

* Which asset managers' BDCs and loan funds matter most (to prioritise Tier B parsing and the sponsor factor).
* Internal rating scale → agency-equivalent map, if one exists.
* Whether CLO positions should be run through `ccflows` with this engine supplying the collateral loss paths (natural, planned) or kept separate.
* Appetite for hand-keying agency tables (a few hours per edition) versus living with the aggregate FRED/FDIC series until a paid feed exists.
