import json

import pandas as pd

from corpcredit.sources import warn as W


def test_warn_transform_drops_amendments(tmp_path, monkeypatch):
    src = W.WARN()
    monkeypatch.setattr(type(src), "raw", property(lambda self: tmp_path))
    pd.DataFrame({"hash_id": ["a", "b"], "postal_code": ["CA", "CA"], "company": ["Acme Widgets, LLC", "Acme Widgets, LLC"], "location": ["LA", "LA"],
                  "notice_date": ["2025-01-02", "2025-02-02"], "effective_date": ["2025-03-01", "2025-04-01"], "jobs": ["120", "5"],
                  "is_temporary": [None, None], "is_closure": ["True", None], "is_amendment": ["False", "True"]}).to_csv(tmp_path / "consolidated.csv", index=False)
    out = {t: df for t, _, df in src.transform(None, None)}
    ev = out["credit_events"]
    assert len(ev) == 1 and ev["amount"].iloc[0] == 120 and ev["detail"].iloc[0] == "closure CA" and ev["borrower_key"].iloc[0] == "acmewidgets"
    assert set(out["macro_series"]["series_id"]) == {"warn:notices", "warn:jobs"}
