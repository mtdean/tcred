#!/usr/bin/env python
"""Validation: does EDGAR filings-distress language lead credit losses?

Needs network (EDGAR full-text search; cached after the first run), FRED_API_KEY
and EDGAR_USER_AGENT. Quarterly 2001+, per component and composite:

- corr(level_t, Δ C&I charge-off rate t→t+4) and corr(Δ4q_t, same)
- NBER recession AUC (contemporaneous)

Writes data/forecasts/filings_distress_validation.csv.

    python scripts/validate_filings_distress.py
"""
from __future__ import annotations

import sys

import pandas as pd


def main() -> int:
    from macrobot.config import SETTINGS
    from macrobot.data.fred import FredSource
    from macrobot.estimation import roc_auc
    from macrobot.models.credit.filings_distress import FilingsDistressModel

    idx = FilingsDistressModel.from_fred().quarterly()
    fred = FredSource()
    start = pd.Timestamp("2000-01-01").date()
    co = fred.get_series("CORBLACBS", start=start).values.astype(float).resample("QE").last()
    rec = fred.get_series("USREC", start=start).values.astype(float).resample("QE").max()
    fwd = co.shift(-4) - co

    rows = []
    for col in [c for c in idx.columns if c.endswith("_z")]:
        x = idx[col]
        d = pd.DataFrame({"x": x, "dx": x.diff(4), "fwd": fwd, "rec": rec}).dropna()
        rows.append({
            "series": col,
            "corr_level_fwd4q_dCO": d["x"].corr(d["fwd"]),
            "corr_d4q_fwd4q_dCO": d["dx"].corr(d["fwd"]),
            "recession_auc": roc_auc(d["rec"].to_numpy(int), d["x"].to_numpy(float)),
            "n": len(d),
        })
    out = pd.DataFrame(rows)
    print(out.round(3).to_string(index=False))
    last = idx.iloc[-1]
    print(f"\nLatest quarter {idx.index[-1].date()}: composite z {last['composite_z']:+.2f}  "
          f"(going concern {last['going_concern_share']:.2%} of 10-K/Qs)")
    path = SETTINGS.forecast_dir / "filings_distress_validation.csv"
    out.to_csv(path, index=False)
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
