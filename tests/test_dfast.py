import json

import pandas as pd

from corpcredit.sources import dfast as F


def test_quarter_end_formats():
    assert F.quarter_end("2026 Q1") == pd.Timestamp("2026-03-31")
    assert F.quarter_end("2026:Q4") == pd.Timestamp("2026-12-31")
    assert F.quarter_end("Q2 2025") == pd.Timestamp("2025-06-30")
    assert pd.isna(F.quarter_end("n/a"))


def test_scenario_link_patterns_across_years():
    html = ('<a href="/supervisionreg/files/2024-Table_4A_Supervisory_Severely_Adverse_Domestic.csv">'
            '<a href="/supervisionreg/files/2022-table_2a_supervisory_baseline_domestic.csv">'
            '<a href="/supervisionreg/files/2026_Final_Supervisory_Severely_Adverse_Domestic.csv">'
            '<a href="/supervisionreg/files/2026_Final_Historic_Domestic.csv">')
    hits = [(y, s.lower()) for _, y, _, s in F.SCEN_RE.findall(html)]
    assert hits == [("2024", "severely_adverse"), ("2022", "baseline"), ("2026", "severely_adverse")]


def test_results_frames_aggregate_and_cross_bank_stats():
    d = pd.DataFrame({
        "exercise_name": ["2026 Stress Test"] * 4, "scenario_name": ["Supervisory Severely Adverse"] * 4,
        "id_rssd": [0, 1, 2, 3], "disclosure_legal_name": ["3 participating bank holding companies", "A", "B", "C"],
        "loss_comml_ind_loan_rate": [9.0, 4.0, 8.0, 20.0], "loss_comml_ind_loan_amt": [None, 1, 2, 3],
        "loss_total_loan_rate": [6.9, 5.0, 6.0, 9.0]})
    r = F.results_frames(d)
    ci = r[(r["universe"] == "dfast_bank_ci")].iloc[0]
    assert ci["value"] == 9.0 and ci["n_obs"] == 3 and ci["from_rating"] == "supervisory_severely_adverse"
    ex = json.loads(ci["extra"])
    assert ex["median"] == 8.0 and ex["max"] == 20.0
    assert set(r.loc[r["universe"].str.startswith("dfast_bank:"), "from_rating"]) == {"supervisory_severely_adverse:ci", "supervisory_severely_adverse:total"}


MLR_HTML = """<table><thead><tr><th rowspan=2>Sector</th><th rowspan=2>Security status</th><th rowspan=2>Rating class</th>
<th colspan=3>Loan-level loss rates (percent)</th><th>Portfolio-level loss rates (percent)</th></tr>
<tr><th>25th</th><th>Median</th><th>75th</th><th>Average</th></tr></thead>
<tr><td>Nonfinancial</td><td>Secured</td><td>Non-investment grade</td><td>4.5</td><td>5.2</td><td>13.9</td><td>8.3</td></tr>
<tr><td>Nonfinancial</td><td>Unsecured</td><td>Investment grade</td><td>0.7</td><td>1.2</td><td>2.7</td><td>1.3</td></tr></table>
<table><tr><th>Variable</th><th>Mnemonic</th><th>Description</th></tr><tr><td>Facility type</td><td>facility_type_cat</td><td>1 is revolving</td></tr></table>
<table><tr><th>Hypothetical portfolio</th><th>Loss rate</th></tr><tr><td>Lower-risk</td><td>2.1</td></tr><tr><td>Typical</td><td>5.8</td></tr><tr><td>Higher-risk</td><td>8.5</td></tr></table>"""


def test_modeled_frames_segments_and_portfolios():
    m = F.modeled_frames(MLR_HTML, "2025").set_index("from_rating")
    assert m.loc["nonfinancial_secured_nig", "value"] == 8.3
    assert json.loads(m.loc["nonfinancial_secured_nig", "extra"])["median"] == 5.2
    assert m.loc["nonfinancial_unsecured_ig", "value"] == 1.3
    assert (m.loc["portfolio_low", "value"], m.loc["portfolio_typical", "value"], m.loc["portfolio_high", "value"]) == (2.1, 5.8, 8.5)


def test_portfolio_to_tape(tmp_path):
    p = tmp_path / "corporate-typical-risk-2025.csv"
    p.write_text("loan_id,committed_exposure_amt,utilized_exposure_amt,interest_rate,term,orig_year,facility_type_cat,lien_position_cat,rating,domestic_flag,naics_two_digit_cat,interest_rate_variability,guarantor_flag\n"
                 "1,618000,0,0.0,15,2017,1,1,BB,1,54,0,4\n"
                 "2,3468000,2089000,0.0656,NA,2011,1,1,BB,1,44,2,1\n"
                 "3,2778000,2778000,0.0371,144,2017,7,3,B,1,62,1,1\n")
    t = F.portfolio_to_tape(p, "2024-12-31", base_rate_pct=4.5)
    a, b, c = t["loans"]
    assert (a["facility_type"], a["funded"], a["spread_bps"]) == ("revolver", 0.0, F.SPREAD_BY_RATING["BB"])  # undrawn: spread by rating
    assert b["reference_rate"] == "SOFR" and round(b["spread_bps"]) == 206 and b["maturity"] == "2027-12-31"  # NA term -> 36 months
    assert (c["facility_type"], c["lien"], c["reference_rate"], c["coupon_fixed"]) == ("term_loan", "unsecured", "fixed", 3.71)
    for loan in t["loans"]:
        assert {"loan_id", "borrower", "facility_type", "lien", "par", "spread_bps", "maturity"} <= set(loan)
