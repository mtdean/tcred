# Engine priors vs public evidence (generated 2026-12-19 by `corpcredit priors`)

Each engine prior next to what the loaded public data imply. Regenerate after loads; do not edit by hand. Method and caveats:
module docstring of `src/corpcredit/models/priors.py`. Parameters change only by a reviewed edit to `models/params.py`.

| prior | engine | parameter | evidence | band | n | verdict |
|---|---|---|---|---|---|---|
| `lgd:abl_revolver` | 0.200 | `LGD_DEFAULTS('first', 'large_corporate') − 0.10 revolver` | 0.154 (raw 0.069) | 0.082–0.227 | 26 | consistent |
| `lgd:first_lien` | 0.300 | `LGD_DEFAULTS('first', 'large_corporate')` | 0.268 (raw 0.194) | 0.210–0.326 | 99 | consistent |
| `lgd:second_lien` | 0.550 | `LGD_DEFAULTS('second', 'bsl')` | 0.558 (raw 0.513) | 0.379–0.737 | 21 | consistent |
| `lgd:subordinated` | 0.800 | `LGD_DEFAULTS('subordinated', None)` | 0.842 (raw 0.826) | 0.752–0.931 | 42 | consistent |
| `lgd:unsecured_notes` | 0.600 | `LGD_DEFAULTS('unsecured', None)` | 0.596 (raw 0.555) | 0.511–0.681 | 76 | consistent |
| `lgd:cov_lite_add` | 0.100 | `COV_LITE_LGD_ADD` | 0.062 |  | 26 | direction consistent (n too small to size) |
| `pd:middle_market:bdc_nonaccrual_flow` | 0.038 | `S&P B 1y × MM_PD_MULT` | 0.015 | 0.007–0.035 | 425,090 | engine above lower bound |
| `pd:middle_market:mslp_cohort` | 0.045 | `fundamentals_pd_1y(5x, 2x, middle_market)` | 0.015 | 0.015–0.020 | 1,831 | engine above lower bound |
| `pd:small_business:industry_shape` |  | `SBA_PD5Y_BY_NAICS2` | 0.220 |  | 19 | shape weakly corroborated |

## Basis

- `lgd:abl_revolver`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:first_lien`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:second_lien`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:subordinated`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:unsecured_notes`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:cov_lite_add`: first-lien plan recovery, cov-lite (n=4) vs covenanted (n=22) public debtors
- `pd:middle_market:bdc_nonaccrual_flow`: BDC holdings newly flagged non-accrual per quarter, annualised; by year {2022: 0.0125, 2023: 0.0068, 2024: 0.0072, 2025: 0.0161, 2026: 0.035}; lower bound (footnote flags, no DEs)
- `pd:middle_market:mslp_cohort`: 2020 MSLP cohort: 3.5% bankrupt within 6y (count; 4.6% by amount) → 0.59%/yr × DE 2.5; name-match recall < 100 % → lower bound
- `pd:small_business:industry_shape`: Spearman rank correlation: SBA 5y charge-off by NAICS-2 vs Census BDS firm death rate (1–19 employees, 1979–latest)
