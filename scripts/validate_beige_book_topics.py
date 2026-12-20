#!/usr/bin/env python
"""Validation: do Beige Book topic scores (FinBERT) lead the data they describe?

Needs the cached Beige Book text, FinBERT (scores cached after the first run)
and FRED_API_KEY. Two parts, both point-in-time (a month sees only releases
published by its month end):

1. **Leads.** corr(topic score at month t, change in its target over t → t+h),
   2001+, the pandemic months (2020-03..2021-12) excluded from both ends.
   Overall tone vs real GDP growth is the Balke-Petersen (2002) check.
2. **Out-of-sample gain.** Each pairing below adds the score to an existing
   direct forecast and compares expanding-window RMSE against the same model
   without it, on the same 2001+ sample (Diebold-Mariano t, Newey-West, h lags).
   A score earns a place in a model only with DM t < −1.65 (gain at 10%) and
   no subperiod where it hurts by more than 5%.

Writes data/forecasts/beige_book_topics_validation.csv.

    python scripts/validate_beige_book_topics.py
"""
from __future__ import annotations

import sys
import warnings
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd

PANDEMIC = (pd.Timestamp("2020-03-01"), pd.Timestamp("2021-12-31"))
PERIODS = (("2006-26", "2006", "2026"), ("2006-12", "2006", "2012"), ("2013-19", "2013", "2019"),
           ("2022+", "2022", "2026"))


def dm_t(e: np.ndarray, b: np.ndarray, h: int) -> float:
    d = e ** 2 - b ** 2
    v = np.var(d)
    for lag in range(1, h + 1):
        v += 2 * (1 - lag / (h + 1)) * np.cov(d[lag:], d[:-lag])[0, 1]
    return float(d.mean() / np.sqrt(v / len(d)))


def in_pandemic(t: pd.Timestamp) -> bool:
    return bool(PANDEMIC[0] <= t <= PANDEMIC[1])


def unemployment_oos(bb_monthly: pd.DataFrame, extra: str) -> pd.DataFrame:
    """unemployment_direct with vs without `extra` (a column of bb_monthly)."""
    from macrobot.data.base import Panel
    from macrobot.models.macro.unemployment import UnemploymentConfig, UnemploymentDirectModel

    base_cfg = replace(UnemploymentConfig(), sample_start=date(2001, 6, 1))
    full = UnemploymentDirectModel.from_fred(base_cfg)
    frame = full.frame.copy()
    frame[extra] = bb_monthly[extra].reindex(frame.index)
    aug_cfg = replace(base_cfg, features=(*base_cfg.features, extra))
    u = frame["unrate"]
    rows = []
    for t in pd.date_range("2006-01-31", u.last_valid_index(), freq="ME"):
        if in_pandemic(t) or pd.isna(u.get(t)) or pd.isna(frame[extra].get(t)):
            continue
        sub = Panel(frame=frame.loc[:t], source="fred")
        try:
            mb = UnemploymentDirectModel(base_cfg).fit(sub)
            ma = UnemploymentDirectModel(aug_cfg).fit(sub)
        except ValueError:
            continue
        for h in base_cfg.horizons_m:
            tt = t + pd.offsets.MonthEnd(h)
            if tt not in u.index or pd.isna(u.get(tt)) or in_pandemic(tt):
                continue
            if h not in mb.fits or h not in ma.fits:
                continue
            rows.append({"origin": t, "h": h, "actual": u[tt],
                         "base": u[t] + mb.predicted_change(h),
                         "aug": u[t] + ma.predicted_change(h)})
    return pd.DataFrame(rows)


def summarize(per: pd.DataFrame, label: str) -> list[dict]:
    out = []
    for h, g in per.groupby("h"):
        for name, lo, hi in PERIODS:
            s = g[(g["origin"] >= lo) & (g["origin"] <= f"{hi}-12-31")]
            if len(s) < 12:
                continue
            ea, eb = (s["aug"] - s["actual"]).to_numpy(), (s["base"] - s["actual"]).to_numpy()
            out.append({"test": label, "h": int(h), "period": name, "n": len(s),
                        "rel_rmse": float(np.sqrt(np.mean(ea ** 2)) / np.sqrt(np.mean(eb ** 2))),
                        "dm_t": dm_t(ea, eb, int(h))})
    return out


def main() -> int:
    warnings.filterwarnings("ignore")
    from macrobot.config import SETTINGS
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.beige_book_topics import BeigeBookTopicsModel

    bb = BeigeBookTopicsModel.from_fred(refresh=False)
    tone, dirn, neg = bb.monthly("tone"), bb.monthly("direction"), bb.monthly("neg_share")
    fred = FredSource()

    def fm(sid: str, how: str = "mean") -> pd.Series:
        s = fred.get_series(sid, start=date(1999, 1, 1)).values.astype(float)
        return getattr(s.resample("ME"), how)()

    def fq(sid: str) -> pd.Series:
        return fred.get_series(sid, start=date(1999, 1, 1)).values.astype(float)

    unrate, core = fm("UNRATE"), fm("PCEPILFE")
    pce = fm("PCEC96")
    starts = fm("HOUST")
    gdp = fq("GDPC1").resample("ME").last().ffill()
    co = fq("CORCCACBS").resample("ME").last().ffill()       # card charge-offs, quarterly
    wages = fm("CES0500000003")

    targets = {
        # score, sign expected, target series built as change over t → t+h
        "labor tone → Δunemployment 6m": (tone["labor"], -1, unrate.shift(-6) - unrate),
        "labor neg share → Δunemployment 6m": (neg["labor"], +1, unrate.shift(-6) - unrate),
        "prices direction → Δcore PCE inflation 6m": (
            dirn["prices"], +1,
            (100 * np.log(core).diff(12)).shift(-6) - 100 * np.log(core).diff(12)),
        "wages direction → wage growth next 12m": (
            dirn["wages"], +1, (100 * np.log(wages).diff(12)).shift(-12)),
        "consumer tone → real PCE growth next 6m": (
            tone["consumer"], +1, 200 * (np.log(pce).shift(-6) - np.log(pce))),
        "housing tone → starts growth next 12m": (
            tone["housing"], +1, 100 * (np.log(starts).shift(-12) - np.log(starts))),
        "credit quality tone → Δcard charge-offs 12m": (
            tone["credit_quality"], -1, co.shift(-12) - co),
        "overall tone → real GDP growth, same year (Balke-Petersen)": (
            tone["overall"], +1, 100 * np.log(gdp).diff(12)),
        "outlook tone → real GDP growth next 12m": (
            tone["outlook"], +1, 100 * (np.log(gdp).shift(-12) - np.log(gdp))),
    }
    print(f"Releases scored: {bb.index['date'].nunique()} "
          f"({bb.index['date'].min().date()} → {bb.index['date'].max().date()})\n")
    print("1. Leads (monthly, 2001+, pandemic excluded) — corr, expected sign")
    lead_rows = []
    for name, (x, sign, y) in targets.items():
        d = pd.concat([x.rename("x"), y.rename("y")], axis=1).loc["2001":].dropna()
        d = d[~d.index.to_series().map(in_pandemic)]
        c = float(d["x"].corr(d["y"]))
        ok = "✓" if np.sign(c) == sign else "✗"
        lead_rows.append({"test": name, "corr": c, "n": len(d), "sign_ok": ok})
        print(f"   {ok} {name:58s} {c:+.2f}  (n={len(d)})")

    print("\n2. Out-of-sample: unemployment_direct + Beige Book labor score (2001+ sample)")
    oos = []
    for extra in ("labor", "labor_neg"):
        bbm = pd.DataFrame({"labor": tone["labor"], "labor_neg": neg["labor"]})
        per = unemployment_oos(bbm, extra)
        oos += summarize(per, f"unemployment + bb {extra}")
    res = pd.DataFrame(oos)
    piv = res.pivot_table(index=["test", "h"], columns="period", values="rel_rmse")
    dm = res[res["period"] == "2006-26"].set_index(["test", "h"])["dm_t"]
    piv["dm_t"] = dm
    print(piv.round(3).to_string())
    out = SETTINGS.forecast_dir / "beige_book_topics_validation.csv"
    pd.concat([pd.DataFrame(lead_rows), res]).to_csv(out, index=False)
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
