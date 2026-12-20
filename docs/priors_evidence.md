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
| `pd:middle_market:hard` | 0.025 | `fundamentals_pd_1y(5x, 2x) × PIK_SPLIT p_hard` | 0.021 | 0.011–0.045 | 264,373 | engine above lower bound |
| `pd:middle_market:broad` | 0.045 | `fundamentals_pd_1y(5x, 2x)` | 0.038 | 0.031–0.056 | 259,606 | consistent |
| `pd:middle_market:mslp_cohort` | 0.045 | `fundamentals_pd_1y(5x, 2x, middle_market)` | 0.015 | 0.015–0.020 | 1,831 | engine above lower bound |
| `pd:small_business:industry_shape` |  | `SBA_PD5Y_BY_NAICS2` | 0.220 |  | 19 | shape weakly corroborated |

## Basis

- `lgd:abl_revolver`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:first_lien`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:second_lien`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:subordinated`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:unsecured_notes`: ch 11 plan recovery estimates (edgar_plans), 1 − recovery discounted 8% over 15 months; band = ±1.96 se
- `lgd:cov_lite_add`: first-lien plan recovery, cov-lite (n=4) vs covenanted (n=22) public debtors
- `pd:middle_market:hard`: BDC positions 2022-2026 (`corpcredit pik`), hard definition, annualised; by year 2022: 2.4%, 2023: 1.1%, 2024: 1.2%, 2025: 2.1%, 2026: 4.5%; non-accrual flags incomplete → lower bound
- `pd:middle_market:broad`: BDC positions 2022-2026 (`corpcredit pik`), broad definition, annualised; by year 2022: 5.5%, 2023: 3.1%, 2024: 3.1%, 2025: 3.7%, 2026: 5.5%; broad = hard + bad-PIK onset (PIK marked < 90)
- `pd:middle_market:mslp_cohort`: 2020 MSLP cohort: 3.5% bankrupt within 6y (count; 4.6% by amount) → 0.59%/yr × DE 2.5; name-match recall < 100 % → lower bound
- `pd:small_business:industry_shape`: Spearman rank correlation: SBA 5y charge-off by NAICS-2 vs Census BDS firm death rate (1–19 employees, 1979–latest)
