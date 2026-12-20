# Tape fields: what each one does, and what the engine assumes when it is blank

Fill `examples/tape_template.csv` (column names are the tape fields), then:

```
corpcredit tape check my_tape.csv --map config/tape_map.template.json      # what the engine will assume; problems; public-data matches
corpcredit tape import my_tape.csv --map config/tape_map.template.json --out tape.json
corpcredit simulate --tape tape.json --scenario severe --html report.html
```

A desk system export with its own column names needs a map like `config/tape_map.example.json` (column renames, unit transforms,
facility / lien value maps). Never commit a real tape: keep tapes under `data/` (git-ignored). JSON schema: `docs/tape.schema.json`.

## Required

| field | meaning | notes |
|---|---|---|
| `loan_id` | unique facility id | duplicates are rejected |
| `borrower` | obligor name | facilities with the same name share one idiosyncratic draw (default together). Spell it the same way on every facility, or set `borrower_group` |
| `facility_type` | `term_loan` `revolver` `ddtl` `unitranche` `second_lien` `bond` `other` | drives CCF and the revolver LGD credit |
| `lien` | `first` `second` `unsecured` `subordinated` | drives LGD |
| `par` | commitment, currency units | |
| `spread_bps` | margin over the reference rate, **bps** (5.25 % = 525) | `tape check` flags values under 25 |
| `maturity` | YYYY-MM-DD | must be after `as_of` |

## Probability of default

The PD for each loan comes from the first of these that is available (`tape check` → "PD source"):

1. `pd_1y` override (column `pd_1y`, or `overrides.pd_curve` in JSON) — the desk's view wins.
2. `rating` — agency symbol (`B+`, `B2`) or an internal grade mapped to letters. S&P 1981–2024 cohort curve for the letter, ± notch. Middle market × 1.3.
3. Fundamentals (`leverage` = debt / EBITDA, `interest_coverage` = EBITDA / interest; or `ebitda`, `total_debt`, `interest_expense` and they are computed) — public-company bankruptcy tables give the shape, scaled so 5x / 2x hits the segment level (middle market 4.5 % broad).
4. `segment = small_business` — SBA 5-year rate by `industry` (NAICS-2) and loan size.
5. Nothing: a letter implied from the segment.

| field | blank → |
|---|---|
| `segment` | `middle_market` |
| `industry` | `unknown`: all such loans share one industry factor (more concentrated than reality if they are in fact spread out) |
| `origination` | no seasoning (small business only: young loans default less in year 1) |
| `price` (mark, % of par) | 100: no market-implied PD floor. Below 97 the PD is floored at the N-PORT price-bucket default rate, decaying over 24 months |
| `pik_bps` | 0. PIK > 0 with a mark ≥ 90 is **good PIK** (hazard × 2); PIK with a mark < 90 is **bad PIK** — a default under the broad definition |

## Loss given default

| field | blank → |
|---|---|
| `lien` | required |
| `covenant_lite` | false. True adds 10 pts of LGD |
| `lgd_mean` override | segment × lien default (first-lien MM 0.42, BSL 0.32; second 0.55–0.65; unsecured 0.60; subordinated 0.80) |
| middle-market defaults | 55 % hard (full LGD draw), 45 % soft (bad PIK that never turns hard: LGD × 0.37). `simulate --all-defaults-hard` turns the split off |

## Exposure at default

| field | blank → |
|---|---|
| `funded` | par for term loans; 0 for revolvers / DDTLs |
| `ccf` override | revolver 38 % (desk decision 2026-12-18), DDTL 75 % of the undrawn amount drawn by default |
| `amortization_pct_pa` | 0 (bullet) |

## Cash flows and pricing

| field | blank → |
|---|---|
| `floor_bps` | 0 |
| `reference_rate` / `coupon_fixed` | SOFR (latest FRED value or the scenario path) + spread; set `coupon_fixed` (%) for fixed-rate loans |
| `oid_points`, `upfront_fee_bps`, `undrawn_fee_bps` | 0 |
| `non_call_months`, `call_premium_points` | 0: prepayable at par from month 1 |

## Dependence

| field | blank → |
|---|---|
| `borrower_group` | the borrower name: set it to the platform / parent so add-ons and sister companies default together |
| `sponsor` | none: no sponsor factor |
