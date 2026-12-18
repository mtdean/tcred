import json

from corpcredit.sources import refs


def test_flatten_transition_rows_sum_to_100():
    df = refs.flatten(json.loads(refs.PARAMS.read_text()))
    t = df[df.table_kind == "transition_1y"]
    sums = t.groupby("from_rating")["value"].sum()
    assert ((sums - 100).abs() < 0.2).all(), sums
    assert df.ref_id.is_unique
    assert set(df.table_kind) >= {"cum_default", "recovery", "correlation", "ead_ccf", "stress_anchor"}
