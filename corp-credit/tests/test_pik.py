"""models/pik.py on a toy BDC panel: position keying across loan_id changes, hard vs broad events."""
import duckdb

from corpcredit.models import pik


def _con():
    con = duckdb.connect()
    con.execute("create table loans (loan_id varchar, source varchar, borrower_key varchar, borrower_name varchar, lien varchar, facility_type varchar, maturity_date timestamp)")
    con.execute("create table loan_observations (loan_id varchar, source varchar, holder_id varchar, as_of timestamp, par double, fair_value double, cost double, pik boolean, status varchar)")
    # position A: cash at par, then a NEW loan_id (rate text changed) paying PIK marked 85 -> bad-PIK onset, then non-accrual
    # position B: cash at par throughout (2000 quarters' worth across many borrowers so rates() passes its n filter)
    con.execute("insert into loans values ('a1','bdc','acme','Acme Inc','first','term_loan','2029-06-30'), ('a2','bdc','acme','Acme Inc','first','term_loan','2029-06-30'), ('j1','bdc','investments','Investments','first','term_loan','2029-06-30')")
    qs = ["2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31"]
    con.execute(f"insert into loan_observations values ('j1','bdc','1','{qs[0]}',100,80,100,true,'performing'), ('a1','bdc','1','{qs[0]}',100,100,100,false,'performing'), ('a2','bdc','1','{qs[1]}',100,85,100,true,'performing'), ('a2','bdc','1','{qs[2]}',100,60,100,true,'non_accrual')")
    for i in range(400):
        con.execute(f"insert into loans values ('b{i}','bdc','b{i}','Borrower {i} LLC','first','term_loan','2030-01-31')")
        for q in qs:
            con.execute(f"insert into loan_observations values ('b{i}','bdc','2','{q}',100,99,100,false,'performing')")
    return con


def test_position_key_survives_loan_id_change_and_counts_definitions():
    df = pik.panel(_con())
    a = df[df.pk.str.contains("acme")]
    assert len(a) == 3 and a["consec"].iloc[1:].all()          # one position across a1 -> a2
    assert not df.pk.str.contains("investments").any()          # schedule-heading 'borrowers' dropped
    r = pik.rates(df).loc[2023]
    assert r.k_hard == 1                                         # the non-accrual quarter
    assert r.k_broad == 1                                        # bad-PIK onset (A's later non-accrual is not a new broad event)


def test_private_credit_z_uses_reported_totals():
    import duckdb
    import pandas as pd
    from corpcredit.models.nowcast import private_credit_z
    con = duckdb.connect()
    q = pd.date_range("2023-03-31", periods=12, freq="QE")
    vals = [0.9] * 8 + [0.9, 1.4, 1.8, 2.2]                     # reported non-accrual share rises at the end
    con.execute("create table macro_series as select * from (values " + ",".join(
        f"('bdc_nonaccrual:all:pct_fv_reported', DATE '{d.date()}', {v}, '{{}}')" for d, v in zip(q, vals)) +
        ") t(series_id, period, value, extra)")
    z = private_credit_z(con)
    assert z is not None and {"z_private", "bdc_hard_ann_pct", "bdc_nonaccrual_reported_pct"} <= set(z.columns)
    assert abs(float(z["z_private"].iloc[:5].mean())) < 0.5     # flat stretch reads near zero
    assert z["z_private"].iloc[-1] < z["z_private"].iloc[0] - 0.3  # rising reported stock -> stress (negative Z)
