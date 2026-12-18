#!/usr/bin/env python
"""Out-of-sample check of `unemployment_direct` vs no change.

Monthly expanding-window origins 2000-01 .. latest−24m: refit on data through
each origin, forecast u_{t+h} for h in the configured horizons, score against
the actual rate. Origins or targets in 2020-03..2021-12 are excluded (the
pandemic jump; reported separately). Prints relative RMSE and the
Diebold-Mariano t (Newey-West, h lags) overall and by subperiod, and writes
data/forecasts/unemployment_validation.csv. Needs network + FRED_API_KEY.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from macrobot.config import SETTINGS
from macrobot.data.base import Panel
from macrobot.models.macro.unemployment import UnemploymentDirectModel

PANDEMIC = (pd.Timestamp("2020-03-01"), pd.Timestamp("2021-12-31"))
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
    full = UnemploymentDirectModel.from_fred()
    frame = full.frame
    assert frame is not None
    u = frame["unrate"]
    horizons = full.config.horizons_m
    rows: list[dict] = []
    origins = pd.date_range("2000-01-31", u.last_valid_index(), freq="ME")
    for t in origins:
        if PANDEMIC[0] <= t <= PANDEMIC[1] or pd.isna(u.get(t)):
            continue          # (October 2025 was never collected: shutdown)
        m = UnemploymentDirectModel(full.config).fit(Panel(frame=frame.loc[:t], source="fred"))
        for h in horizons:
            tt = t + pd.offsets.MonthEnd(h)
            if tt not in u.index or pd.isna(u.get(tt)) or PANDEMIC[0] <= tt <= PANDEMIC[1]:
                continue
            if h not in m.fits:
                continue
            rows.append({"origin": t, "h": h, "actual": u[tt],
                         "model": u[t] + m.predicted_change(h), "no_change": u[t]})
    per = pd.DataFrame(rows)
    out = []
    for h in horizons:
        g = per[per["h"] == h]
        for name, lo, hi in PERIODS:
            k = (g["origin"] >= pd.Timestamp(lo)) & (g["origin"] <= pd.Timestamp(f"{hi}-12-31"))
            e = (g.loc[k, "model"] - g.loc[k, "actual"]).to_numpy()
            b = (g.loc[k, "no_change"] - g.loc[k, "actual"]).to_numpy()
            if len(e) < 24:
                continue
            out.append({"h_months": h, "period": name, "n": len(e),
                        "rel_rmse": float(np.sqrt((e ** 2).mean() / (b ** 2).mean())),
                        "dm_t": dm_t(e, b, h)})
    res = pd.DataFrame(out)
    print(res.pivot(index="h_months", columns="period", values="rel_rmse").round(3).to_string())
    print("\nDiebold-Mariano t (negative = model better):")
    print(res.pivot(index="h_months", columns="period", values="dm_t").round(1).to_string())
    path = SETTINGS.forecast_dir / "unemployment_validation.csv"
    res.to_csv(path, index=False)
    print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
