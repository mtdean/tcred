import pandas as pd

from corpcredit.models import covenants as C


def test_trends_shares_and_medians():
    d = pd.DataFrame({"doc_url": ["a", "a", "b", "c"], "doc_date": pd.to_datetime(["2024-03-01"] * 4), "covenant_type": ["total_leverage", "interest_coverage", "net_leverage", "first_lien_leverage"],
                      "comparator": ["max", "min", "max", "max"], "threshold": [4.0, 3.0, 5.0, 6.0], "units": "x", "springing": [False, False, False, True],
                      "applies_to": ["all", "all", "revolver", "revolver"], "agreement_cov_lite": [False, False, True, True]})
    t = C.trends(d)[0]
    assert t["agreements"] == 3 and abs(t["share_maintenance_all_lenders"] - 1 / 3) < 1e-9 and abs(t["share_cov_lite"] - 2 / 3) < 1e-9
    assert t["median_max_leverage"] == 4.5 and t["median_min_interest_coverage"] == 3.0
