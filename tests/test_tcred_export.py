import json

import duckdb

from corpcredit.models import tcred_export as T


def test_export_aligns_dates_and_skips_missing_sources(tmp_path):
    con = duckdb.connect()
    con.execute("create table macro_series (series_id varchar, period timestamp, value double)")
    con.execute("""insert into macro_series values ('fjc_bk:business_ch11', '2025-03-31', 600), ('fjc_bk:business_ch11', '2025-04-30', 620),
                   ('snc:criticized_pct_committed', '2025-12-31', 8.6)""")
    out = T.build(con, tmp_path / "t.json")
    d = json.loads(out.read_text())
    titles = {p["title"]: p for p in d["panels"]}
    fjc = {s["id"]: s for s in titles["Business Bankruptcies (FJC)"]["series"]}
    assert fjc["CC_FJC_CH11"]["points"] == [["2025-03-01", 600.0], ["2025-04-01", 620.0]]   # monthly -> 1st of month
    assert titles["Shared National Credit"]["series"][0]["points"] == [["2025-01-01", 8.6]]   # annual -> 1 January
    assert "Private Credit: BDC Non-Accruals" not in titles                                    # series with no data are omitted
