#!/usr/bin/env python
"""Validation: do Board speeches tell us something before the next FOMC statement?

Needs cached speeches (`data.fed_speeches`), cached FOMC text and FRED_API_KEY.

1. **Lead on the next meeting.** For each scheduled statement, the mean stance
   of policy speeches between the previous statement and the day before this one,
   against (a) the change in statement stance and (b) the 2-year yield's change
   from the previous statement day to the day before this one (what the market
   moved while speeches were coming out) and on the statement day itself.
2. **Chair speech days.** The 2-year yield's move on days the Chair gives a
   policy speech, against that speech's stance minus the Chair's previous one.
3. **Out of sample.** Δ funds rate over h months on the market proxy (bill or
   note yield minus funds) ± speech stance_45d z, monthly origins 2010+
   (expanding window from 2006), Diebold-Mariano t. Same promotion rule as
   the other text scores.

Writes data/forecasts/fed_speeches_validation.csv.

    python scripts/validate_fed_speeches.py
"""
from __future__ import annotations

import sys
import warnings
from datetime import date

import numpy as np
import pandas as pd
from validate_fomc_stance import TENOR, dm_t, ols_predict

PERIODS = (("2010-26", "2010", "2026"), ("2010-15", "2010", "2015"), ("2016-21", "2016", "2021"),
           ("2022+", "2022", "2026"))


def main() -> int:
    warnings.filterwarnings("ignore")
    from macrobot.config import SETTINGS
    from macrobot.data.fred import FredSource
    from macrobot.models.macro.fed_speeches import FedSpeechesConfig, FedSpeechesModel
    from macrobot.models.macro.fomc_stance import FomcStanceConfig, FomcStanceModel

    sp = FedSpeechesModel.from_fred(FedSpeechesConfig(llm_live=False), refresh=False)
    speeches = sp._require()
    fomc = FomcStanceModel.from_fred(FomcStanceConfig(llm_live=False), refresh=False)
    st = fomc._require()
    st = st[st["kind"] == "statement"].sort_values("released").reset_index(drop=True)
    fred = FredSource()

    def fd(sid: str) -> pd.Series:
        return fred.get_series(sid, start=date(2004, 1, 1)).values.astype(float).dropna()

    y2, dff = fd("DGS2"), fd("DFF")
    print(f"Policy speeches scored: {len(speeches)} ({speeches['date'].min().date()} → "
          f"{speeches['date'].max().date()}); Chair: {int(speeches['chair'].sum())}\n")

    def y_at(t: pd.Timestamp) -> float:
        s = y2.loc[:t]
        return float(s.iloc[-1]) if len(s) else np.nan

    rows = []
    for i in range(1, len(st)):
        prev, cur = st.loc[i - 1, "released"], st.loc[i, "released"]
        win = speeches[(speeches["date"] > prev) & (speeches["date"] < cur)]
        if len(win) < 2 or cur.year < 2006:
            continue
        before = cur - pd.Timedelta(days=1)
        rows.append({"meeting": cur, "speech": win["index"].mean(), "n": len(win),
                     "d_stmt": st.loc[i, "chg"],
                     "d2y_between": 100 * (y_at(before) - y_at(prev)),
                     "d2y_day": 100 * (y_at(cur) - y_at(before))})
    ev = pd.DataFrame(rows).dropna()
    ev["speech_dm"] = ev["speech"] - ev["speech"].expanding().mean().shift(1)
    print(f"1. Speeches between meetings (n meetings = {len(ev)})")
    out = []
    for col, label in (("d_stmt", "next statement's stance change"),
                       ("d2y_between", "2y move between meetings (bp)"),
                       ("d2y_day", "2y move on the statement day (bp)")):
        c = float(ev["speech_dm"].corr(ev[col]))
        print(f"   speech stance vs {label:36s} corr {c:+.2f}")
        out.append({"test": f"between meetings: {label}", "corr": c, "n": len(ev)})

    ch = speeches[speeches["chair"]].sort_values("date").copy()
    ch["chg"] = ch["index"].diff()
    cr = []
    for r in ch.dropna(subset=["chg"]).itertuples():
        if r.date in y2.index:
            prev_y = y_at(r.date - pd.Timedelta(days=1))
            cr.append({"chg": r.chg, "d2y": 100 * (y2[r.date] - prev_y)})
    cr = pd.DataFrame(cr)
    c = float(cr["chg"].corr(cr["d2y"]))
    print(f"\n2. Chair speech days (n={len(cr)}): Δ Chair stance vs 2y move  corr {c:+.2f}")
    out.append({"test": "chair speech day", "corr": c, "n": len(cr)})

    print("\n3. Out of sample: Δ funds rate over h months, market proxy ± speech stance")
    stance = sp.monthly()["stance_z"]
    ffm = dff.resample("ME").last()
    res = []
    for h, tenor in TENOR.items():
        frame = pd.DataFrame({"ff": ffm, "y": fd(tenor).resample("ME").last(),
                              "speech": stance}).dropna(subset=["ff", "y"])
        frame["mkt"] = frame["y"] - frame["ff"]
        frame["target"] = frame["ff"].shift(-h) - frame["ff"]
        per = []
        for t in frame.loc["2010-01-31":].index:
            train = frame.loc[:t].iloc[:-h].dropna(subset=["target", "mkt", "speech"])
            now = frame.loc[t]
            if len(train) < 36 or pd.isna(now["speech"]) or pd.isna(now["target"]):
                continue
            base = ols_predict(train[["mkt"]].to_numpy(), train["target"].to_numpy(),
                               np.array([now["mkt"]]))
            aug = ols_predict(train[["mkt", "speech"]].to_numpy(), train["target"].to_numpy(),
                              np.array([now["mkt"], now["speech"]]))
            per.append({"origin": t, "actual": now["target"], "base": base, "aug": aug})
        per = pd.DataFrame(per)
        for name, lo, hi in PERIODS:
            s = per[(per["origin"] >= lo) & (per["origin"] <= f"{hi}-12-31")]
            if len(s) < 12:
                continue
            ea, eb = (s["aug"] - s["actual"]).to_numpy(), (s["base"] - s["actual"]).to_numpy()
            res.append({"test": "ff + speech stance", "h": h, "period": name, "n": len(s),
                        "rel_rmse": float(np.sqrt(np.mean(ea ** 2)) / np.sqrt(np.mean(eb ** 2))),
                        "dm_t": dm_t(ea, eb, h)})
    res = pd.DataFrame(res)
    piv = res.pivot_table(index=["test", "h"], columns="period", values="rel_rmse")
    piv["dm_t"] = res[res["period"] == "2010-26"].set_index(["test", "h"])["dm_t"]
    print(piv.round(3).to_string())
    path = SETTINGS.forecast_dir / "fed_speeches_validation.csv"
    pd.concat([pd.DataFrame(out), res]).to_csv(path, index=False)
    print(f"\nWrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
