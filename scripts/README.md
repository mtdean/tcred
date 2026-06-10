# scripts/

Operational / validation scripts that need network or API keys (so they live outside the
package and are not run in tests).

## validate_acm_termpremium.py
Reproduction check for the ACM model: fits macrobot's ACM from FRED, loads the NY Fed's
published ACM 10y term premium, and reports correlation / RMSE / bias of the two series.

Requirements: network access, `FRED_API_KEY` in the environment, and `xlrd` to read the
NY Fed `.xls` (`pip install xlrd`). Run from the repo root:

```bash
export FRED_API_KEY=...
python scripts/validate_acm_termpremium.py --start 1990-01-01
# or, if you've downloaded the NY Fed workbook locally:
python scripts/validate_acm_termpremium.py --nyfed-file ACMTermPremium.xls
```

Outputs `data/forecasts/acm_tp10_validation.csv` and `.png`. Exit code 0 if the level
correlation clears the threshold (default 0.90). The comparison logic itself
(`macrobot.reporting.validation.compare_series`) is unit-tested in `tests/test_validation.py`.
