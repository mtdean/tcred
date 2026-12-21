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


# ---------------------------------------------------------------- edgar_petition extractor
from corpcredit.sources import edgar_petition as EP  # noqa: E402

ITEM_204 = ("Item 1.03 Bankruptcy. On May 1 the Company filed. Item 2.04 Triggering Events that Accelerate a Direct Financial Obligation. "
            "The filing of the Chapter 11 Cases described above in Item 1.03 constitutes an event of default that accelerated the Company’s obligations "
            "under the following debt instruments: ● Approximately $14.3 million of outstanding principal and approximately $0.4 million of issued but "
            "undrawn letters of credit under the Credit Agreement (the “Revolving ABL Credit Agreement”). ● Approximately $206.8 million of outstanding "
            "principal under the Convertible Notes issued pursuant to the Indenture. Item 3.01 Notice of Delisting.")


def test_item_204_revolver_balance_and_lc():
    c = EP.extract_candidates(EP.clean_text(ITEM_204), None, True)
    b = EP.choose([{**x, "doc": "d"} for x in c])
    assert (b["drawn"], b["lc"], b["mixed"], b["in_item_2_04"]) == (14.3e6, 0.4e6, False, True)


def test_mixed_credit_agreement_and_dip_are_not_revolver_draws():
    mixed = "As of the Petition Date, approximately $414.3 million of borrowings were outstanding under the First Lien Credit Agreement, which includes the revolving credit facility and term loan."
    b = EP.choose([{**x, "doc": "d"} for x in EP.extract_candidates(mixed)])
    assert b["mixed"] is True
    dip = "The DIP Facility will provide a $75 million revolving credit facility, of which $30 million of borrowings will be available on the Petition Date."
    assert EP.extract_candidates(dip) == []


def test_zero_drawn_and_summed_tranches():
    z = "As of the Petition Date, there were no amounts outstanding under the Revolving Credit Facility, and approximately $5.2 million of letters of credit were issued thereunder."
    b = EP.choose([{**x, "doc": "d"} for x in EP.extract_candidates(z)])
    assert (b["drawn"], b["lc"]) == (0.0, 5.2e6)
    two = ("As of the Petition Date, approximately $60.0 million of revolving loans were outstanding under the ABL Facility; "
           "as of the Petition Date, approximately $25.0 million of FILO loans were outstanding under the ABL Facility.")
    b = EP.choose([{**x, "doc": "d"} for x in EP.extract_candidates(two)])
    assert b["drawn"] == 85e6 and b["components"] == 2


def test_amount_classification():
    k = {a["value"]: a["kind"] for a in EP._amounts("a revolving facility with commitments of $150 million, of which $87.5 million of borrowings were outstanding and $12.1 million of letters of credit were issued")}
    assert k == {150e6: "commitment", 87.5e6: "drawn", 12.1e6: "lc"}


def test_attribution_regressions_from_real_filings():
    def drawn(t):
        b = EP.choose([{**x, "doc": "d"} for x in EP.extract_candidates(t)])
        return None if b is None else (round(b["drawn"] / 1e6, 1), b["mixed"])
    # total for the whole credit agreement is not the revolver balance
    assert drawn("As of the Petition Date, a total of approximately $22.635 billion was outstanding in principal amount under the TCEH Credit Agreement, which included approximately $2.054 billion under a revolving credit facility, approximately $19.2 billion of term loans.") == (2054.0, False)
    # the amount belongs to the instrument named right after it
    assert drawn("As of the Petition Date, the borrowings consisted of: (A) $500,000,000 outstanding in term loans and (B) approximately $3,100,000,000 in revolving loans.") == (3100.0, False)
    # 'of which' inherits the facility; the line size is a commitment
    assert drawn("The total line of credit under the Multicurrency Facility is $100 million, of which $72 million in principal amount is outstanding as of the Commencement Date.") == (72.0, False)
    # premiums and total funded debt are not balances
    assert drawn("On the Petition Date, the Company incurred a prepayment premium of $5.5 million upon acceleration of the loans under the revolving credit facility.") is None
    assert drawn("As of the Petition Date, the Debtors had approximately $129.7 million of funded principal debt, consisting of obligations under the Prepetition ABL Facility") is None


def test_lc_adjacency_respectively_and_collective_totals():
    def b(t):
        x = EP.choose([{**c, "doc": "d"} for c in EP.extract_candidates(t)])
        return None if x is None else (round(x["drawn"] / 1e6, 2), x["lc"] and round(x["lc"] / 1e6, 2))
    assert b("As of the Petition Date, an aggregate balance of approximately $75.7 million remains outstanding under the ABL Facility, in addition to letters of credit issued and outstanding thereunder with face amounts of approximately $5.9 million.") == (75.7, 5.9)
    assert b("As of the Petition Date, there was $60.0 million, $15.0 million and $9.9 million of borrowings outstanding under the ABL Facility, the Standard General Credit Agreement and the Standard General Loan Agreement, respectively.") == (60.0, None)
    assert b("As of the Petition Date, the aggregate amount outstanding under the Prepetition ABL Facility was not less than $130,507,000 (collectively, together with accrued interest and outstanding letters of credit), consisting of $110,580,000 of revolving loans.") == (110.58, None)
    assert b("As of the Petition Date, the Debtors entered into a stalking horse Asset Purchase Agreement for a purchase price including the assumption of $2.5 million under the ABL Facility.") is None
