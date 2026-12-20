# Engine PD backtest on BDC positions (generated 2026-12-20 by `corpcredit backtest`)

Predicted (engine, unrated middle-market loan with the position's mark and PIK flag) vs realised 4-quarter default. Method and
caveats: module docstring of `src/corpcredit/models/backtest.py`. Hard = non-accrual (lower bound); broad = hard or bad-PIK onset.

Position-quarters: 141,087 · middle-market ρ 0.149 · AUC of engine PD for hard default: 0.771

## By cohort year

| year | n | z next 4Q | hard: TTC | hard: PIT | hard: realised | broad: TTC | broad: PIT | broad: realised |
|---|---|---|---|---|---|---|---|---|
| 2021 | 3,220 | +0.47 | 1.51 % | 0.62 % | 2.98 % | 2.45 % | 1.08 % | 4.72 % |
| 2022 | 16,170 | +0.03 | 1.98 % | 1.33 % | 1.06 % | 3.35 % | 2.40 % | 2.85 % |
| 2023 | 46,279 | -0.06 | 1.92 % | 1.40 % | 0.95 % | 3.20 % | 2.47 % | 2.99 % |
| 2024 | 55,542 | -0.11 | 1.93 % | 1.49 % | 1.55 % | 3.10 % | 2.51 % | 3.64 % |
| 2025 | 19,876 | -0.06 | 1.98 % | 1.47 % | 4.91 % | 3.10 % | 2.40 % | 7.68 % |
| all | 141,087 | -0.06 | 1.93 % | 1.42 % | 1.80 % | 3.15 % | 2.44 % | 3.92 % |

## By mark bucket × PIK (rank-ordering)

| mark | PIK | n | hard: engine | hard: realised | broad: engine | broad: realised |
|---|---|---|---|---|---|---|
| >=97 | no | 68,514 | 0.85 % | 0.54 % | 1.54 % | 1.01 % |
| >=97 | yes | 6,976 | 3.12 % | 2.95 % | 5.67 % | 9.93 % |
| 90-97 | no | 15,996 | 2.09 % | 1.77 % | 3.79 % | 5.42 % |
| 90-97 | yes | 2,403 | 4.56 % | 4.66 % | 8.28 % | 33.21 % |
| 80-90 | no | 5,069 | 3.79 % | 3.96 % | 6.90 % | 13.04 % |
| 80-90 | yes | 1,064 | 8.11 % | 10.90 % | 14.74 % | 10.90 % |
| 70-80 | no | 2,009 | 5.63 % | 6.52 % | 10.23 % | 13.09 % |
| 70-80 | yes | 397 | 16.56 % | 29.22 % | 30.12 % | 29.22 % |
| <70 | no | 10,926 | 5.63 % | 4.00 % | 10.23 % | 7.54 % |
| <70 | yes | 1,045 | 16.56 % | 28.71 % | 30.12 % | 28.71 % |
| n/a | no | 26,137 | 0.85 % | 0.81 % | 1.54 % | 1.89 % |
| n/a | yes | 551 | 3.12 % | 11.07 % | 5.67 % | 26.50 % |
