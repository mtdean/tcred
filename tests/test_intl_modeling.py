"""Modeling tables and readiness checks: no look-ahead, target alignment, AUC (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.intl import modeling as M
from macrobot.data.intl.crises import EVENT_COLUMNS
from macrobot.models.credit import credit_cycle_validation as V

Q = pd.date_range("1990-03-31", "2012-12-31", freq="QE")


def _tidy() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for cc in ("ES", "FR"):
        gap = np.cumsum(rng.normal(size=len(Q)))
        unemp = 8 + np.cumsum(rng.normal(0, 0.2, size=len(Q)))
        for sid, sector, concept, vals in ((f"BIS_GAP_{cc}", "PNFS", "credit_gap", gap),
                                           (f"OECD_UNEMP_{cc}", "HH", "unemployment", unemp)):
            rows.append(pd.DataFrame({"series_id": sid, "country": cc, "sector": sector,
                                      "concept": concept, "unit": "x", "period": Q,
                                      "value": vals, "source": "t"}))
    return pd.concat(rows, ignore_index=True)


EVENTS = pd.DataFrame([("ES", pd.Timestamp("2008-01-01"), pd.Timestamp("2010-12-01"), "year",
                        "JST", False)], columns=EVENT_COLUMNS)


def test_features_are_lagged_and_expanding_and_targets_lead():
    tidy = _tidy()
    q = M.quarterly_panel(tidy, EVENTS)
    es = q[q["country"] == "ES"].set_index("quarter")
    raw = tidy[tidy["series_id"] == "BIS_GAP_ES"].set_index("period")["value"]
    # lag 1: the feature at q equals the gap at q-1
    assert es.loc[Q[10], "f_credit_gap_any"] == raw[Q[9]]
    # expanding z: changing a future value does not change today's z
    t2 = tidy.copy()
    t2.loc[(t2["series_id"] == "BIS_GAP_ES") & (t2["period"] == Q[-1]), "value"] += 100
    es2 = M.quarterly_panel(t2, EVENTS).query("country == 'ES'").set_index("quarter")
    assert es2.loc[Q[60], "z_credit_gap_any"] == es.loc[Q[60], "z_credit_gap_any"]
    # 4-quarter-ahead unemployment change
    u = tidy[tidy["series_id"] == "OECD_UNEMP_ES"].set_index("period")["value"]
    assert np.isclose(es.loc[Q[20], "y_unemp_d4"], u[Q[24]] - u[Q[20]])
    assert es.loc[pd.Timestamp("2007-09-30"), "y_crisis_1_4"] == 1.0
    assert es.loc[pd.Timestamp("2006-06-30"), "y_crisis_5_12"] == 1.0
    assert q.loc[q["country"] == "FR", "y_crisis_1_4"].isna().all()  # FR has no events: uncovered


def test_auc_and_loco_logit_on_separable_data():
    assert V.auc(np.array([0.1, 0.2, 0.8, 0.9]), np.array([0, 0, 1, 1])) == 1.0
    assert np.isnan(V.auc(np.array([0.1, 0.2]), np.array([0, 0])))
    rng = np.random.default_rng(1)
    n = 600
    x = rng.normal(size=n)
    y = (x + rng.normal(0, 0.5, size=n) > 1.5).astype(float)
    q = pd.DataFrame({"country": np.repeat(list("ABCDEF"), n // 6), "x": x, "y": y})
    r = V.loco_logit(q, "y", ["x"])
    assert r["auc_loco"] > 0.9 and r["countries"] == 6
    q["z"] = 2 * q["x"] + rng.normal(0, 0.1, size=n)
    o = V.loco_ols(q, "z", ["x"])
    assert o["oos_r2_vs_zero"] > 0.95


def test_jst_annual_panel_growth_and_wars():
    years = list(range(1905, 1925))
    raw = pd.DataFrame({"iso": "USA", "year": years, "tloans": np.linspace(100, 200, 20),
                        "cpi": 1.0, "gdp": 1000.0, "hpnom": 1.0, "crisisJST": 0})
    a = M.jst_annual_panel(raw)
    assert not set(range(1914, 1920)) & set(a["year"])
    r = a.set_index("year")
    assert np.isclose(r.loc[1906, "dl_real_loans"], 100 * np.log(raw.loc[1, "tloans"] /
                                                                  raw.loc[0, "tloans"]))
    assert np.isclose(r.loc[1912, "dl_real_loans_l1"], r.loc[1911, "dl_real_loans"])


def test_quarters_to_crisis_and_dj_negatives():
    from macrobot.models.credit.credit_cycle_validation import quarters_to_crisis

    q = pd.DataFrame({"country": "ES", "quarter": pd.date_range("2000-03-31", "2012-12-31",
                                                                freq="QE")})
    ev = EVENTS.assign(start=pd.Timestamp("2008-02-01"))
    ev = pd.concat([ev, ev.assign(country="FR", start=pd.Timestamp("2020-03-01"), covid=True)])
    t = quarters_to_crisis(q, ev).set_index("quarter")
    assert t.loc[pd.Timestamp("2007-12-31"), "ttc"] == 1
    assert t.loc[pd.Timestamp("2003-03-31"), "ttc"] == 20
    assert not t.loc[pd.Timestamp("2006-03-31"), "clean_neg"]   # inside the 20-quarter run-up
    assert t.loc[pd.Timestamp("2002-12-31"), "clean_neg"]      # 21 quarters before
    assert t.loc[pd.Timestamp("2008-09-30"), "in_crisis"]
