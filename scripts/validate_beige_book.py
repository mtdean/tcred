#!/usr/bin/env python
"""Validation: does the Beige Book credit-stress index lead credit losses?

Needs network (federalreserve.gov text, cached after the first run) + FRED_API_KEY.
Quarterly, 2001+:

1. corr(BB credit-stress z_t, Δ C&I charge-off rate t→t+4) — does soft data lead
   realized losses? Same for the SLOOS net-tightening share (hard-ish benchmark).
2. AUC of the index for NBER recession quarters (contemporaneous, and 2q ahead).
3. corr(BB tone z, real GDP growth) — the Balke-Petersen (2002) stylized fact that
   Beige Book language tracks activity.

Writes data/forecasts/beige_book_validation.csv (the quarterly panel).

    python scripts/validate_beige_book.py
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd


def main() -> int:
    from macrobot.config import SETTINGS
    from macrobot.data.fred import FredSource
    from macrobot.estimation import roc_auc
    from macrobot.models.credit.beige_book import BeigeBookCreditModel

    bb = BeigeBookCreditModel.from_fred()
    q = bb.quarterly()
    fred = FredSource()

    def fq(sid: str, how: str = "mean") -> pd.Series:
        s = fred.get_series(sid, start=pd.Timestamp("2000-01-01").date()).values.astype(float)
        return getattr(s.resample("QE"), how)()

    panel = pd.DataFrame({
        "bb_stress_z": q["credit_stress_z"],
        "bb_tone_z": q["tone_z"],
        "chargeoff": fq("CORBLACBS", "last"),
        "sloos": fq("DRTSCILM"),
        "usrec": fq("USREC", "max"),
        "gdp_g": fq("GDPC1", "last").pct_change() * 400,
    }).loc["2001":]
    panel["d4_chargeoff_fwd"] = panel["chargeoff"].shift(-4) - panel["chargeoff"]

    def corr(a: str, b: str) -> float:
        d = panel[[a, b]].dropna()
        return float(d[a].corr(d[b]))

    def auc(col: str, lead: int) -> float:
        d = pd.DataFrame({"x": panel[col], "y": panel["usrec"].shift(-lead)}).dropna()
        return roc_auc(d["y"].to_numpy(int), d["x"].to_numpy(float))

    print(f"releases scored: {len(bb.index)}  ({bb.index.index.min().date()} → "
          f"{bb.index.index.max().date()})")
    print("\nLead on realized losses — corr with Δ charge-off rate over next 4q:")
    print(f"  Beige Book credit stress z : {corr('bb_stress_z', 'd4_chargeoff_fwd'):+.3f}")
    print(f"  SLOOS net % tightening     : {corr('sloos', 'd4_chargeoff_fwd'):+.3f}")
    print(f"  corr(BB stress, SLOOS)     : {corr('bb_stress_z', 'sloos'):+.3f}")
    print("\nNBER recession AUC (BB credit stress z):")
    print(f"  contemporaneous: {auc('bb_stress_z', 0):.3f}   2q ahead: {auc('bb_stress_z', 2):.3f}")
    print(f"\nBalke-Petersen check — corr(BB tone z, real GDP growth): "
          f"{corr('bb_tone_z', 'gdp_g'):+.3f}")
    last = bb.index.iloc[-1]
    print(f"\nLatest release {bb.index.index[-1].date()}: stress z {last['credit_stress_z']:+.2f}, "
          f"tone z {last['tone_z']:+.2f}")
    out = SETTINGS.forecast_dir / "beige_book_validation.csv"
    panel.to_csv(out)
    print(f"\nWrote {out}")
    return 0 if np.isfinite(corr("bb_stress_z", "d4_chargeoff_fwd")) else 1


if __name__ == "__main__":
    sys.exit(main())
