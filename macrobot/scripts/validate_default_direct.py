#!/usr/bin/env python
"""Validation: does `default_cycle_direct` beat persistence across credit cycles?

Needs FRED_API_KEY (pulls are cached). Expanding-window pseudo-out-of-sample on
the C&I charge-off rate (`CORBLACBS`), final-vintage data, origins 1997Q1 to the
last origin with a realized h-quarter outcome. At each origin both models are
refit on data through that origin only.

Reports RMSE relative to persistence (the loss rate at the origin) for the direct
model and the iterated `default_cycle` hazard, overall and by subperiod, with a
Diebold-Mariano t-statistic (Newey-West, h−1 lags; negative = model better).

Writes data/forecasts/default_direct_validation.csv (one row per origin and horizon).

    python scripts/validate_default_direct.py
"""
from __future__ import annotations

import sys
from datetime import date

import numpy as np
import pandas as pd

HORIZONS = (1, 2, 4, 6, 8)
FIRST_ORIGIN = pd.Timestamp("1997-03-31")
PERIODS = {
    "all": (None, None),
    "1997-2007": (None, "2007-12-31"),
    "2008-2015": ("2008-01-01", "2015-12-31"),
    "2016+": ("2016-01-01", None),
}


def dm_stat(e_model: np.ndarray, e_bench: np.ndarray, h: int) -> float:
    """Diebold-Mariano t on squared-error loss with a Newey-West (h−1 lag) variance."""
    d = e_model ** 2 - e_bench ** 2
    n, m = len(d), d.mean()
    gam = [((d[k:] - m) * (d[: n - k] - m)).sum() / n for k in range(h)]
    v = (gam[0] + 2 * sum(gam[1:])) / n
    return float(m / np.sqrt(v)) if v > 0 else float("nan")


def main() -> int:
    from macrobot.config import SETTINGS
    from macrobot.data.base import Panel
    from macrobot.data.fred import FredSource
    from macrobot.models.credit.default_cycle import (
        DefaultCycleConfig,
        DefaultCycleDirectConfig,
        DefaultCycleDirectModel,
        DefaultCycleModel,
    )

    dcfg, icfg = DefaultCycleDirectConfig(), DefaultCycleConfig()
    fred = FredSource()

    def fq(sid: str, how: str = "mean") -> pd.Series:
        s = fred.get_series(sid, start=date(1980, 1, 1)).values.astype(float)
        return getattr(s.resample("QE"), how)()

    panel = pd.DataFrame({
        "loss": fq(dcfg.loss_series, "last"),
        "unrate": fq(dcfg.unrate_series),
        "sloos": fq(dcfg.sloos_series),
        "credit": fq(icfg.spread_series),
        "slope": fq(icfg.slope_series),
    })
    panel = panel[panel.index >= pd.Timestamp(dcfg.sample_start)].dropna(subset=["loss"])
    loss = panel["loss"]

    rows = []
    max_h = max(HORIZONS)
    for t in loss.index[(loss.index >= FIRST_ORIGIN)]:
        hist = panel[panel.index <= t]
        direct = DefaultCycleDirectModel(
            DefaultCycleDirectConfig(horizon_q=max_h)).fit(Panel(frame=hist, source="fred"))
        d_fc = direct.forecast().frame.set_index("variable")["point"]
        iterated = DefaultCycleModel(DefaultCycleConfig(horizon_q=max_h)).fit(
            Panel(frame=hist[["loss", "credit", "slope", "unrate"]].dropna(), source="fred"))
        i_fc = iterated.forecast().frame.set_index("variable")["point"]
        pos = loss.index.get_loc(t)
        for h in HORIZONS:
            if pos + h >= len(loss):
                continue
            rows.append({"origin": t, "h": h, "realized": float(loss.iloc[pos + h]),
                         "persistence": float(loss.loc[t]),
                         "default_cycle_direct": float(d_fc[f"default_rate_h{h}"]),
                         "default_cycle": float(i_fc[f"default_rate_h{h}"])})
    res = pd.DataFrame(rows)

    print("RMSE relative to persistence (DM t vs persistence; negative = better)\n")
    for h in HORIZONS:
        sub_h = res[res["h"] == h]
        cells = []
        for label, (lo, hi) in PERIODS.items():
            s = sub_h
            if lo:
                s = s[s["origin"] >= lo]
            if hi:
                s = s[s["origin"] <= hi]
            e_p = (s["persistence"] - s["realized"]).to_numpy()
            rmse_p = np.sqrt(np.mean(e_p ** 2))
            parts = []
            for mid in ("default_cycle_direct", "default_cycle"):
                e_m = (s[mid] - s["realized"]).to_numpy()
                rel = np.sqrt(np.mean(e_m ** 2)) / rmse_p
                parts.append(f"{rel:.2f} ({dm_stat(e_m, e_p, h):+.1f})")
            cells.append(f"{label} n={len(s)}: direct {parts[0]}, iterated {parts[1]}")
        print(f"h={h}q")
        for c in cells:
            print("   " + c)

    out = SETTINGS.forecast_dir / "default_direct_validation.csv"
    res.to_csv(out, index=False)
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
