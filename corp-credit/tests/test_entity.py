"""Entity keys (models/entity.py) and lookup resolution / watchlist alerts (models/lookup.py) on a toy warehouse."""
import duckdb
import pandas as pd

from corpcredit.models import lookup
from corpcredit.models.entity import ek, ek_core


def test_keys_normalise_suffixes_tranches_and_pe_structure():
    assert ek("Zips Car Wash, LLC 3") == ek("Zips Car Wash, LLC - DIP") == ek("Zips Car Wash LLC") == "zipscarwash"
    assert ek("Studio 54 LLC") == "studio54"                                   # a number in the name survives
    assert ek("Transnetyx Inc. (Revolver) [Member]") == "transnetyx"
    assert ek("INNIO Group Holding GmbH") == ek("Innio Group Holding")
    assert ek_core("Lonestar Polaris Topco, LP") == ek_core("Lonestar Polaris Buyer LLC") == "lonestarpolaris"
    assert ek_core("Keystone Acquisition Corp.") != ek_core("Keystone Group, L.L.C.")   # single-word cores are not merged
    assert ek("ACME WIDGETS TERM LOAN B 1L 06/2029", holding_title=True) == "acmewidgets"


def _con():
    con = duckdb.connect()
    xref = pd.DataFrame([
        ("bdc", "loans", "acmewidgetsllc", "Acme Widgets, LLC", None, 3, "acmewidgets", "acmewidgets", "nm:acmewidgets"),
        ("courtlistener_bk", "credit_events", "acmewidgetsllc", "Acme Widgets LLC", None, 1, "acmewidgets", "acmewidgets", "nm:acmewidgets")],
        columns=["source", "tbl", "borrower_key", "name", "cik", "n_rows", "ek", "ek_core", "entity_id"])
    con.register("entity_xref", xref)
    con.execute("create table loans as select * from (values ('l1','bdc','acmewidgetsllc','Acme Widgets, LLC','term_loan','first',600.0,timestamp '2029-01-01',null::double)) t(loan_id,source,borrower_key,borrower_name,facility_type,lien,spread_bps,maturity_date,pik_rate)")
    today = pd.Timestamp.today().normalize()
    q1, q0 = (today - pd.Timedelta(days=30)).date(), (today - pd.Timedelta(days=120)).date()
    con.execute(f"""create table loan_observations as select * from (values
        ('l1','bdc','111',timestamp '{q0}',100.0,95.0,100.0,95.0,false,'performing',null::varchar),
        ('l1','bdc','111',timestamp '{q1}',100.0,70.0,100.0,70.0,true,'non_accrual',null::varchar)) t(loan_id,source,holder_id,as_of,par,fair_value,cost,price,pik,status,extra)""")
    con.execute(f"create table credit_events as select * from (values ('courtlistener_bk','acmewidgetsllc','Acme Widgets LLC',timestamp '{q1}','bankruptcy_filing',null::double,null::double,'deb 26-10001')) t(source,borrower_key,borrower_name,event_date,event_type,amount,recovery_rate,detail)")
    con.execute("create table entities (entity_id varchar, name varchar)")
    return con


def test_resolve_and_watchlist_alerts(tmp_path):
    con = _con()
    r = lookup.resolve(con, "ACME WIDGETS INC")
    assert r.iloc[0]["entity_id"] == "nm:acmewidgets" and r.iloc[0]["how"] == "exact"
    f = tmp_path / "w.csv"
    f.write_text("name,entity_id,note\nAcme Widgets,,\n")
    doc = lookup.run_watchlist(con, f, 60, out=tmp_path / "w.json")
    sev = [a["severity"] for a in doc["names"][0]["alerts"]]
    texts = " ".join(a["text"] for a in doc["names"][0]["alerts"])
    assert sev[0] == "critical" and "bankruptcy_filing" in texts and "non-accrual" in texts and "PIK newly" in texts
