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
    from macrobot.models.credit.filings_distress import FilingsDistressModel, lead_statistics

    idx = FilingsDistressModel.from_fred().quarterly()
    fred = FredSource()
    start = pd.Timestamp("2000-01-01").date()
    co = fred.get_series("CORBLACBS", start=start).values.astype(float).resample("QE").last()
    rec = fred.get_series("USREC", start=start).values.astype(float).resample("QE").max()

    out = lead_statistics(idx, co, rec)
    print(out.round(3).to_string(index=False))
    last = idx.iloc[-1]
    print(f"\nLatest quarter {idx.index[-1].date()}: going concern "
          f"{last['going_concern_share']:.2%} of 10-K/Qs, "
          f"Δ4q z {last['going_concern_z_chg4q']:+.2f}")
    path = SETTINGS.forecast_dir / "filings_distress_validation.csv"
    out.to_csv(path, index=False)
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
