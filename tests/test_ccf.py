import pandas as pd

from corpcredit.models import ccf


def test_default_episodes_merge_events_within_gap():
    ev = pd.DataFrame({"cik": ["1", "1", "1", "2"], "event_type": ["covenant_breach", "bankruptcy", "bankruptcy", "payment_default"],
                       "event_date": pd.to_datetime(["2015-01-10", "2015-04-01", "2020-06-01", "2019-03-01"])})
    e = ccf.default_episodes(ev).sort_values(["cik", "default_date"]).reset_index(drop=True)
    assert len(e) == 3
    assert e.loc[0, "default_date"] == pd.Timestamp("2015-01-10") and e.loc[0, "bankruptcy"]  # breach then petition = one episode
    assert e.loc[1, "default_date"] == pd.Timestamp("2020-06-01")                              # chapter 22: new episode
    assert not e.loc[2, "bankruptcy"]


def _panel(rows):
    return pd.DataFrame(rows, columns=["loan_id", "cik", "name", "as_of", "limit_amt", "drawn"]).assign(as_of=lambda d: pd.to_datetime(d["as_of"]))


def test_cohort_pairs_ccf_and_facility_choice():
    panel = _panel([
        ("r1", "1", "Co", "2019-03-31", 100.0, 20.0), ("r1", "1", "Co", "2019-12-31", 100.0, 60.0), ("r1", "1", "Co", "2020-03-31", 100.0, 84.0),
        ("r2", "1", "Co", "2019-03-31", 10.0, 0.0), ("r2", "1", "Co", "2020-03-31", 10.0, 10.0),   # smaller facility: ignored
        ("r9", "2", "Full", "2019-03-31", 50.0, 49.0), ("r9", "2", "Full", "2020-03-31", 50.0, 50.0),  # <5% undrawn at reference: excluded
    ])
    anchor = pd.DataFrame({"cik": ["1", "2"], "anchor_date": pd.to_datetime(["2020-05-15", "2020-05-15"])})
    x = ccf.cohort_pairs(panel, anchor)
    assert list(x["cik"]) == ["1"]
    r = x.iloc[0]
    assert r["loan_id"] == "r1" and r["t_r"] == pd.Timestamp("2019-03-31") and r["t_d"] == pd.Timestamp("2020-03-31")
    assert abs(r["ccf"] - (84 - 20) / 80) < 1e-12 and r["u_r"] == 0.2 and r["gap_days"] == 45


def test_cohort_pairs_requires_recent_observation():
    panel = _panel([("r1", "1", "Co", "2018-03-31", 100.0, 20.0), ("r1", "1", "Co", "2019-03-31", 100.0, 50.0)])
    anchor = pd.DataFrame({"cik": ["1"], "anchor_date": pd.to_datetime(["2020-06-30"])})  # last report 15 months before default
    assert ccf.cohort_pairs(panel, anchor).empty


def test_stats_truncation_pooled_and_ci():
    x = pd.DataFrame({"ccf": [-0.5, 0.0, 0.5, 1.5] * 5, "D_d": [0, 0, 50, 150] * 5, "D_r": [50, 0, 0, 0] * 5, "undrawn_r": [100] * 20,
                      "u_r": [0.2] * 20, "u_d": [0.3] * 20, "ead_over_limit": [0.3] * 20, "limit_change": [0.0] * 20})
    s = ccf._stats(x)
    assert s["mean_trunc01"] == (0 + 0 + 0.5 + 1.0) / 4
    assert s["pooled"] == (-50 + 0 + 50 + 150) / 400
    assert s["share_negative"] == 0.25 and s["ci"]["mean_trunc01_90"][0] <= s["mean_trunc01"] <= s["ci"]["mean_trunc01_90"][1]
