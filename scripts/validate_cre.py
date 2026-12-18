#!/usr/bin/env python
"""Out-of-sample check of `cre_cycle` vs persistence (bank CRE delinquency).

Quarterly expanding-window origins 2000Q1 .. latest−4q: refit on data through
each origin, forecast the delinquency rate h = 1..4 quarters ahead, score
against the actual. Prints relative RMSE and the Diebold-Mariano t (Newey-West,
h lags) overall and by subperiod; writes data/forecasts/cre_validation.csv.
Needs network + FRED_API_KEY.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import Panel
from macrobot.models.credit.cre_cycle import CreCycleModel

PERIODS = (("all", "2000", "2026"), ("2000-07", "2000", "2007"), ("2008-15", "2008", "2015"),
           ("2016+", "2016", "2026"))


def dm_t(e: np.ndarray, b: np.ndarray, h: int) -> float:
    d = e ** 2 - b ** 2
    v = np.var(d)
    for lag in range(1, h + 1):
        v += 2 * (1 - lag / (h + 1)) * np.cov(d[lag:], d[:-lag])[0, 1]
    return float(d.mean() / np.sqrt(v / len(d)))


def main() -> int:
    warnings.filterwarnings("ignore")
    full = CreCycleModel.from_fred()
    frame = full.frame
    assert frame is not None
    dq = frame["delinquency"]
    rows = []
    for t in pd.date_range("2000-03-31", dq.last_valid_index(), freq="QE"):
        try:
            m = CreCycleModel(full.config).fit(Panel(frame=frame.loc[:t], source="fred"))
        except ValueError:
            continue
        for h in m.fits:
            tt = t + pd.offsets.QuarterEnd(h)
            if tt in dq.index and pd.notna(dq.get(tt)):
                rows.append({"origin": t, "h": h, "actual": dq[tt],
                             "model": m.predicted_rate(h), "persistence": dq[t]})
    per = pd.DataFrame(rows)
    out = []
    for h in sorted(per["h"].unique()):
        g = per[per["h"] == h]
        for name, lo, hi in PERIODS:
            k = (g["origin"] >= pd.Timestamp(lo)) & (g["origin"] <= pd.Timestamp(f"{hi}-12-31"))
            e = (g.loc[k, "model"] - g.loc[k, "actual"]).to_numpy()
            b = (g.loc[k, "persistence"] - g.loc[k, "actual"]).to_numpy()
            out.append({"h_quarters": h, "period": name, "n": len(e),
                        "rel_rmse": float(np.sqrt((e ** 2).mean() / (b ** 2).mean())),
                        "dm_t": dm_t(e, b, h)})
    res = pd.DataFrame(out)
    print(res.pivot(index="h_quarters", columns="period", values="rel_rmse").round(3).to_string())
    print("\nDiebold-Mariano t (negative = model better):")
    print(res.pivot(index="h_quarters", columns="period", values="dm_t").round(1).to_string())
    path = SETTINGS.forecast_dir / "cre_validation.csv"
    res.to_csv(path, index=False)
    print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
