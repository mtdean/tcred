#!/usr/bin/env python
"""Validation: does FOMC text stance carry information about the policy path?

Needs the cached FOMC text (`data.fomc`) and FRED_API_KEY. Two parts:

1. **Measurement (event study).** On each scheduled statement day, the change
   in the 2-year Treasury yield (close before → close of the day) against the
   change in statement stance vs the previous statement. A stance measure that
   reads the text the way the market does should move with it. The same test on
   minutes release days.
2. **Information beyond market pricing (out of sample).** Monthly origins. The
   market's expected change in the funds rate over h months is proxied by the
   h-month bill or note yield minus the effective funds rate (DGS3MO / DGS6MO /
   DGS1 for h = 3 / 6 / 12). Base forecast: Δff(t→t+h) = a + b·(y_h − ff);
   augmented: + c·stance_z. Expanding window from 2001, origins 2006+,
   Diebold-Mariano t with Newey-West lags. A stance score earns a place in
   `policy_path` only with DM t < −1.65 and no subperiod worse by more than 5%.

Writes data/forecasts/fomc_stance_validation.csv.

    python scripts/validate_fomc_stance.py
"""
from __future__ import annotations

import sys
import warnings
from datetime import date

import numpy as np
import pandas as pd

PERIODS = (("2006-26", "2006", "2026"), ("2006-12", "2006", "2012"), ("2013-19", "2013", "2019"),
           ("2022+", "2022", "2026"))
TENOR = {3: "DGS3MO", 6: "DGS6MO", 12: "DGS1"}


def dm_t(e: np.ndarray, b: np.ndarray, h: int) -> float:
    d = e ** 2 - b ** 2
    v = np.var(d)
    for lag in range(1, h + 1):
        v += 2 * (1 - lag / (h + 1)) * np.cov(d[lag:], d[:-lag])[0, 1]
    return float(d.mean() / np.sqrt(v / len(d)))


def ols_predict(X: np.ndarray, y: np.ndarray, x_new: np.ndarray) -> float:
    A = np.column_stack([np.ones(len(X)), X])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    return float(np.r_[1.0, x_new] @ coef)


def main() -> int:
    warnings.filterwarnings("ignore")
    from macrobot.config import SETTINGS
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.fomc_stance import FomcStanceConfig, FomcStanceModel

    m = FomcStanceModel.from_fred(FomcStanceConfig(llm_live=False), refresh=False)
    docs = m._require()
    fred = FredSource()

    def fd(sid: str) -> pd.Series:
        return fred.get_series(sid, start=date(1999, 1, 1)).values.astype(float).dropna()

    dgs2, dff = fd("DGS2"), fd("DFF")
    counts = docs.groupby("kind").size().to_dict()
    print(f"Documents scored: {counts}  ({docs['meeting'].min().date()} → "
          f"{docs['released'].max().date()})\n")

    print("1. Event study: Δ 2-year yield (bp) on the release day vs Δ stance")
    ev_rows = []
    for kind in ("statement", "minutes"):
        g = docs[docs["kind"] == kind].sort_values("released")
        rows = []
        for r in g.itertuples():
            t = r.released
            if t not in dgs2.index or pd.isna(r.chg):
                continue
            prev = dgs2.loc[:t - pd.Timedelta(days=1)]
            if prev.empty:
                continue
            rows.append({"date": t, "d2y_bp": 100 * (dgs2[t] - prev.iloc[-1]), "dstance": r.chg})
        e = pd.DataFrame(rows)
        c = float(e["d2y_bp"].corr(e["dstance"]))
        beta = float(np.polyfit(e["dstance"], e["d2y_bp"], 1)[0])
        print(f"   {kind:9s} n={len(e):3d}  corr {c:+.2f}  slope {beta:+.1f} bp per unit of index")
        ev_rows.append({"test": f"event {kind}", "corr": c, "slope_bp": beta, "n": len(e)})

    print("\n2. Out of sample: Δ funds rate over h months, market proxy ± stance")
    stance = m.monthly("z")
    ffm = dff.resample("ME").last()
    res_rows = []
    for h, tenor in TENOR.items():
        y = fd(tenor).resample("ME").last()
        frame = pd.DataFrame({"ff": ffm, "y": y, "stance": stance["combined"],
                              "statement": stance["statement"]}).dropna(subset=["ff", "y"])
        frame["mkt"] = frame["y"] - frame["ff"]
        frame["target"] = frame["ff"].shift(-h) - frame["ff"]
        for col in ("stance", "statement"):
            rows = []
            for t in frame.loc["2006-01-31":].index:
                train = frame.loc[:t].iloc[:-h].dropna(subset=["target", "mkt", col])
                train = train.loc["2001":]
                now = frame.loc[t]
                if len(train) < 48 or pd.isna(now[col]) or pd.isna(now["target"]):
                    continue
                base = ols_predict(train[["mkt"]].to_numpy(), train["target"].to_numpy(),
                                   np.array([now["mkt"]]))
                aug = ols_predict(train[["mkt", col]].to_numpy(), train["target"].to_numpy(),
                                  np.array([now["mkt"], now[col]]))
                rows.append({"origin": t, "actual": now["target"], "base": base, "aug": aug})
            per = pd.DataFrame(rows)
            for name, lo, hi in PERIODS:
                s = per[(per["origin"] >= lo) & (per["origin"] <= f"{hi}-12-31")]
                if len(s) < 12:
                    continue
                ea = (s["aug"] - s["actual"]).to_numpy()
                eb = (s["base"] - s["actual"]).to_numpy()
                res_rows.append({"test": f"ff + {col}", "h": h, "period": name, "n": len(s),
                                 "rel_rmse": float(np.sqrt(np.mean(ea ** 2))
                                                   / np.sqrt(np.mean(eb ** 2))),
                                 "dm_t": dm_t(ea, eb, h)})
    res = pd.DataFrame(res_rows)
    piv = res.pivot_table(index=["test", "h"], columns="period", values="rel_rmse")
    piv["dm_t"] = res[res["period"] == "2006-26"].set_index(["test", "h"])["dm_t"]
    print(piv.round(3).to_string())
    out = SETTINGS.forecast_dir / "fomc_stance_validation.csv"
    pd.concat([pd.DataFrame(ev_rows), res]).to_csv(out, index=False)
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
