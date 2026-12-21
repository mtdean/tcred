#!/usr/bin/env python
"""Validation: does earnings-release tone lead the data each group should know about?

Needs cached releases (`data.edgar_earnings`), FinBERT scores (cached after the
first run) and FRED_API_KEY. Quarterly, point-in-time: a reporting quarter's
reading is used at the end of its filing quarter (when nearly all releases are
out). For each pairing:

- corr(score_t, target change over the next h quarters), expected sign shown;
- out of sample: target change regressed on its own last change (base) vs base
  + score; expanding window, origins 2010+, Diebold-Mariano t (Newey-West).
  A score earns a model slot only with DM t < −1.65 and no subperiod worse by
  more than 5%.

Writes data/forecasts/earnings_tone_validation.csv.

    python scripts/validate_earnings_tone.py
"""
from __future__ import annotations

import sys
import warnings
from datetime import date

import numpy as np
import pandas as pd

PERIODS = (("2010-26", "2010", "2026"), ("2010-17", "2010", "2017"), ("2018-26", "2018", "2026"))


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
    from macrobot.models.credit.earnings_tone import EarningsToneModel

    m = EarningsToneModel.from_fred(refresh=False)
    cells = m._require()
    fred = FredSource()

    def fq(sid: str, how: str = "mean") -> pd.Series:
        s = fred.get_series(sid, start=date(2003, 1, 1)).values.astype(float).dropna()
        return getattr(s.resample("QE"), how)()

    co_all, co_card, co_ci = fq("CORALACBS", "last"), fq("CORCCACBS", "last"), fq("CORBLACBS",
                                                                               "last")
    baa = fq("BAA10Y")
    pce, starts, ip = fq("PCECC96", "last"), fq("HOUST"), fq("INDPRO")
    ur, gdp = fq("UNRATE"), fq("GDPC1", "last")

    def chg(s: pd.Series, h: int) -> pd.Series:
        return s.shift(-h) - s

    def growth(s: pd.Series, h: int) -> pd.Series:
        return 100 * (np.log(s).shift(-h) - np.log(s)) * 4 / h

    def avg(topic: str, col: str = "net_tone") -> pd.Series:
        return pd.concat([m.series(g, topic, col) for g in cells["group"].unique()],
                         axis=1).mean(axis=1)

    tests = [
        ("banks credit tone → Δ all-loan charge-offs 4q", m.series("banks", "credit_quality"),
         -1, chg(co_all, 4), 4),
        ("consumer lenders credit tone → Δ card charge-offs 4q",
         m.series("consumer_lenders", "credit_quality"), -1, chg(co_card, 4), 4),
        ("BDC credit tone → Δ C&I charge-offs 4q", m.series("bdc", "credit_quality"), -1,
         chg(co_ci, 4), 4),
        ("BDC credit tone → Δ Baa-Treasury spread 2q", m.series("bdc", "credit_quality"), -1,
         chg(baa, 2), 2),
        # Disclosed variants: the quarter-on-quarter change in credit tone (releases lean
        # positive and tone is best at the bottom of the loss cycle, so levels may mislead).
        ("banks credit tone change → Δ all-loan charge-offs 4q",
         m.series("banks", "credit_quality", "tone_chg"), -1, chg(co_all, 4), 4),
        ("consumer lenders credit tone change → Δ card charge-offs 4q",
         m.series("consumer_lenders", "credit_quality", "tone_chg"), -1, chg(co_card, 4), 4),
        ("BDC credit tone change → Δ C&I charge-offs 4q",
         m.series("bdc", "credit_quality", "tone_chg"), -1, chg(co_ci, 4), 4),
        ("banks credit phrases → Δ all-loan charge-offs 4q",
         m.series("banks", "results", "credit_phrases_per_k"), +1, chg(co_all, 4), 4),
        ("retail demand tone → real PCE growth 2q", m.series("retail", "demand"), +1,
         growth(pce, 2), 2),
        ("homebuilders demand tone → housing starts growth 4q",
         m.series("homebuilders", "demand"), +1, growth(starts, 4), 4),
        ("transports/industrials demand tone → IP growth 2q",
         m.series("transports_industrials", "demand"), +1, growth(ip, 2), 2),
        ("staffing demand tone → Δ unemployment 2q", m.series("staffing", "demand"), -1,
         chg(ur, 2), 2),
        ("all groups results tone → GDP growth 2q", avg("results"), +1, growth(gdp, 2), 2),
        ("all groups guidance net → GDP growth 2q", avg("results", "guidance_net"), +1,
         growth(gdp, 2), 2),
    ]
    print(f"Releases: {len(m.facts) if m.facts is not None else 0}; cells: {len(cells)}; "
          f"quarters {cells['quarter'].min()} → {cells['quarter'].max()}\n")
    rows = []
    for name, x, sign, y, h in tests:
        d = pd.concat([x.rename("x"), y.rename("y"), y.shift(h).rename("lag")],
                      axis=1).dropna()
        c = float(d["x"].corr(d["y"]))
        per = []
        for t in d.loc["2010":].index:
            train = d.loc[:t].iloc[:-h]
            if len(train) < 16:
                continue
            now = d.loc[t]
            base = ols_predict(train[["lag"]].to_numpy(), train["y"].to_numpy(),
                               np.array([now["lag"]]))
            aug = ols_predict(train[["lag", "x"]].to_numpy(), train["y"].to_numpy(),
                              np.array([now["lag"], now["x"]]))
            per.append({"origin": t, "actual": now["y"], "base": base, "aug": aug})
        per = pd.DataFrame(per)
        rel = {}
        dmt = np.nan
        for pname, lo, hi in PERIODS:
            s = per[(per["origin"] >= lo) & (per["origin"] <= f"{hi}-12-31")] if len(per) else per
            if len(s) < 8:
                continue
            ea, eb = (s["aug"] - s["actual"]).to_numpy(), (s["base"] - s["actual"]).to_numpy()
            rel[pname] = float(np.sqrt(np.mean(ea ** 2)) / np.sqrt(np.mean(eb ** 2)))
            if pname == "2010-26":
                dmt = dm_t(ea, eb, h)
        ok = "✓" if np.sign(c) == sign else "✗"
        rel_txt = " ".join(f"{k} {v:.2f}" for k, v in rel.items())
        print(f"{ok} {name:55s} corr {c:+.2f} (n={len(d)}) | rel RMSE {rel_txt} | DM t {dmt:+.2f}")
        rows.append({"test": name, "corr": c, "sign_ok": ok, "n": len(d), **rel, "dm_t": dmt})
    out = SETTINGS.forecast_dir / "earnings_tone_validation.csv"
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
