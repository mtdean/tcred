#!/usr/bin/env python
"""Reproduction check: macrobot ACM 10y term premium vs. the NY Fed's published ACM series.

Run on a machine with network access and `FRED_API_KEY` set. It (1) fits the macrobot ACM
model from the FRED constant-maturity curve, (2) loads the NY Fed's published ACM term
premium, (3) aligns the 10-year term premia and reports correlation / RMSE / bias, and
(4) writes a CSV and (if matplotlib is available) a comparison plot.

Caveats (see knowledge/papers/adrian-crump-moench-2013.md): the NY Fed model uses GSW
zero-coupon yields and its own 5-factor specification, while this script approximates the
curve by interpolating FRED CMT (`DGS*`) yields to a monthly grid. Expect a high
correlation (especially in changes) rather than an exact level match.

Examples:
    python scripts/validate_acm_termpremium.py
    python scripts/validate_acm_termpremium.py --start 1990-01-01 --nyfed-file ACMTermPremium.xls
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

# NY Fed publishes the ACM term premium as an Excel workbook.
NYFED_ACM_URL = (
    "https://www.newyorkfed.org/medialibrary/media/research/data_indicators/"
    "ACMTermPremium.xls"
)
# Column in the NY Fed file for the 10-year term premium (percent).
NYFED_TP10_COL = "ACMTP10"


def load_nyfed_acm(source: str | Path) -> pd.Series:
    """Load the NY Fed 10y term premium (percent) as a date-indexed Series.

    `source` is a local path or a URL. Reading .xls needs the `xlrd` engine
    (`pip install xlrd`). The file has a daily date column plus ACM* columns.
    """
    df = pd.read_excel(source)
    # Normalize the date column (first column, named "DATE" or similar).
    date_col = df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col])
    df = df.set_index(date_col).sort_index()
    if NYFED_TP10_COL not in df.columns:
        raise KeyError(
            f"{NYFED_TP10_COL} not found. Columns: {list(df.columns)[:12]}..."
        )
    return df[NYFED_TP10_COL].astype(float)


def fit_macrobot_tp10(start: date | None, curve: str = "gsw") -> pd.Series:
    """Fit the macrobot ACM model and return the 10y (120m) term premium (%).
    `curve`: "gsw" (Fed zero-coupon curve, as the NY Fed uses) or "cmt" (FRED
    constant-maturity par yields, interpolated)."""
    from macrobot.models.term_structure.acm import ACMConfig, ACMModel

    # OLS VAR (bias_correct_var=False): the NY Fed's published series is
    # OLS-based, so the like-for-like reproduction comparison must be too.
    cfg = ACMConfig(bias_correct_var=False)
    if curve == "gsw":
        # Default sample 1971-09 (first 10y zero) — the level of the term premium
        # depends on the sample; see ACMZeroCurveConfig.
        model = ACMModel.from_treasury(cfg, start=start or date(1971, 9, 1))
    else:
        model = ACMModel.from_fred(cfg, **({"start": start} if start else {}))
    tp = model.decomposition()["term_premium"]
    if 120 not in tp.columns:
        raise RuntimeError(f"120m term premium missing; columns: {list(tp.columns)}")
    return tp[120].rename("macrobot_tp10")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", type=lambda s: date.fromisoformat(s), default=None,
                   help="earliest observation date (YYYY-MM-DD) for the FRED pull")
    p.add_argument("--nyfed-file", default=None,
                   help="local path to ACMTermPremium.xls (skips the download)")
    p.add_argument("--out-dir", default="data/forecasts",
                   help="directory for the CSV/plot outputs")
    p.add_argument("--corr-threshold", type=float, default=0.90)
    p.add_argument("--curve", choices=("gsw", "cmt"), default="gsw",
                   help="yield curve to fit on: Fed zero-coupon (gsw) or FRED par CMT (cmt)")
    args = p.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Fitting macrobot ACM on the {args.curve} curve ...")
    model_tp = fit_macrobot_tp10(args.start, args.curve)

    src = args.nyfed_file or NYFED_ACM_URL
    print(f"Loading NY Fed ACM term premium from: {src}")
    nyfed_tp = load_nyfed_acm(src)

    from macrobot.reporting.validation import compare_series

    result = compare_series(model_tp, nyfed_tp, corr_threshold=args.corr_threshold)

    print("\n=== ACM 10y term premium: macrobot vs. NY Fed ===")
    for k, v in result.as_dict().items():
        print(f"  {k:>12}: {v}")
    verdict = "PASS" if result.passed else "BELOW THRESHOLD"
    print(f"  verdict: {verdict} (corr_level >= {args.corr_threshold})")

    # Persist the aligned comparison.
    aligned = pd.concat(
        {"macrobot_tp10": model_tp.resample("ME").last(),
         "nyfed_tp10": nyfed_tp.resample("ME").last()},
        axis=1,
    ).dropna()
    csv_path = out_dir / "acm_tp10_validation.csv"
    aligned.to_csv(csv_path)
    print(f"\nWrote {csv_path} ({len(aligned)} rows)")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        ax = aligned.plot(figsize=(10, 5), title="ACM 10y Term Premium: macrobot vs. NY Fed")
        ax.set_ylabel("percent")
        ax.set_xlabel("")
        fig_path = out_dir / "acm_tp10_validation.png"
        ax.figure.savefig(fig_path, dpi=120, bbox_inches="tight")
        print(f"Wrote {fig_path}")
    except Exception as e:  # plotting is optional
        print(f"(skipped plot: {e})")

    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
