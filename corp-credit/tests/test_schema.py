import json
from pathlib import Path

import pandas as pd

from corpcredit import schema


def test_conform_adds_missing_and_casts():
    df = pd.DataFrame({"loan_id": ["a"], "original_amount": ["100"], "origination_date": ["2024-01-15"], "covenant_lite": [True]})
    out = schema.conform(df, "loans")
    assert list(out.columns) == list(schema.TABLES["loans"])
    assert out["original_amount"].dtype == "Float64" and out["original_amount"].iloc[0] == 100
    assert str(out["origination_date"].dtype) == "datetime64[ns]"
    assert out["borrower_name"].isna().all()


def test_rating_to_num_common_scale():
    s = pd.Series(["AAA", "Aaa", "BB-", "Ba3", "B2 (sf)", "CCC+", "D", "WR", "BBB-u"])
    out = schema.rating_to_num(s).tolist()
    assert out[0] == 1 and out[1] == 1
    assert out[2] == out[3] == 13
    assert out[4] == 15 and out[5] == 17 and out[6] == 21
    assert pd.isna(out[7])
    assert out[8] == 10


def test_tape_schema_is_valid_json():
    doc = json.loads(Path(__file__).resolve().parents[1].joinpath("docs/tape.schema.json").read_text())
    req = doc["$defs"]["loan"]["required"]
    assert {"loan_id", "borrower", "par", "spread_bps", "maturity"} <= set(req)
