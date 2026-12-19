"""models/priors.py: verdict logic and the evidence table on an in-memory warehouse."""
import duckdb

from corpcredit.models import priors


def test_verdict_orientation():
    assert priors._verdict(0.30, 0.25, 0.35) == "consistent"
    assert priors._verdict(0.50, 0.25, 0.35).startswith("engine conservative")
    assert priors._verdict(0.10, 0.25, 0.35).startswith("engine aggressive")


def test_lgd_rows_discount_and_map():
    con = duckdb.connect()
    con.execute("create table reference_tables as select * from (values ('edgar_ds','recovery','first_lien',0.80,0.30,100.0), ('edgar_ds','recovery','equity',0.2,0.3,50.0)) t(publisher, table_kind, from_rating, value, value_sd, n_obs)")
    rows = priors.lgd_rows(con)
    assert [r["prior"] for r in rows] == ["lgd:first_lien"]          # equity is not an engine class
    r = rows[0]
    assert abs(r["evidence_raw"] - 0.20) < 1e-9 and r["evidence"] > r["evidence_raw"]   # discounting raises LGD
    assert r["band"][0] < r["evidence"] < r["band"][1]
