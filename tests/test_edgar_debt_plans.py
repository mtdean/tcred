import lxml.html
import pandas as pd

from corpcredit.sources import edgar_debt as D
from corpcredit.sources import edgar_plans as P


# ---------------------------------------------------------------- edgar_debt (FS&Notes facility facts)

def test_period_names_cover_quarterly_and_monthly_zips():
    assert D.period_of("2012q1_notes") == "2012q1"
    assert D.period_of("2010q1_notes_1") == "2010q1"
    assert D.period_of("2026_03_notes") == "2026m03"


def test_facility_key_keeps_facility_axes_and_splits_grid_axes():
    key, other = D.facility_key("CreditFacility=RevolvingCreditFacility;Range=Minimum;VariableRate=BaseRate;LegalEntity=Sub;")
    assert key == "CreditFacility=RevolvingCreditFacility;LegalEntity=Sub"
    assert other == "Range=Minimum;VariableRate=BaseRate"
    assert D.facility_key("") == ("", "")


def test_classify_facility_type_lien_and_reference_rate():
    assert D.classify("CreditFacility=LetterOfCredit;LongtermDebtType=LineOfCredit")["facility_type"] == "other"  # LC sub-limit, not the revolver
    assert D.classify("CreditFacility=RevolvingCreditFacility;LongtermDebtType=LineOfCredit")["facility_type"] == "revolver"
    c = D.classify("DebtInstrument=TermLoanB;LongtermDebtType=SecuredDebt", "VariableRate=SecuredOvernightFinancingRateSofr")
    assert (c["facility_type"], c["lien"], c["reference_rate"]) == ("term_loan", "first", "SOFR")
    assert D.classify("DebtInstrument=SeniorNotesDue2030;LongtermDebtType=UnsecuredDebt")["lien"] == "unsecured"
    assert D.classify("LongtermDebtType=SecondLienTermLoan")["lien"] == "second"
    assert D.classify("DebtInstrument=DelayedDrawTermLoanA")["facility_type"] == "ddtl"


def test_spread_and_rate_units():
    assert round(D.spread_to_bps(0.0175)) == 175      # pure decimal
    assert round(D.spread_to_bps(1.75)) == 175        # filer tagged percent
    assert D.spread_to_bps(0) is None and D.spread_to_bps(None) is None
    assert D.rate_to_pct(0.05) == 5.0 and D.rate_to_pct(6.5) == 6.5


# ---------------------------------------------------------------- edgar_plans (disclosure-statement recoveries)

def test_pct_range_prefers_marked_numbers():
    assert P.pct_range("52.00-55.00 %") == (0.52, 0.55)
    assert P.pct_range("5.0% to 8.0%") == (0.05, 0.08)
    assert P.pct_range("Class 2 holders receive 77.4 %") == (0.774, 0.774)
    assert P.pct_range("N/A") == (None, None)
    assert P.pct_range("[•]%") == (None, None)


def test_bucket_mapping():
    assert P.bucket("GeneralUnsecuredClaims") == "general_unsecured"
    assert P.bucket("Other Secured Claims") == "other_secured"
    assert P.bucket("Class 3: First Lien Credit Facility Claims") == "first_lien"
    assert P.bucket("Second Lien Notes Claims") == "second_lien"
    assert P.bucket("Senior Notes Claims") == "unsecured_notes"
    assert P.bucket("Existing Equity Interests") == "equity"
    assert P.bucket("Intercompany Claims") == "intercompany"


SUMMARY = """<html><body><p>SUMMARY OF EXPECTED RECOVERIES (in millions)</p><table>
<tr><td colspan="9">SUMMARY OF EXPECTED RECOVERIES</td></tr>
<tr><td>Class</td><td></td><td>Claim/Interest</td><td></td><td>Treatment</td><td></td><td colspan="2">Estimated Allowed Claims</td><td colspan="2">Projected Recovery Under the Plan</td></tr>
<tr><td>1</td><td></td><td>Other Secured Claims</td><td></td><td>Unimpaired</td><td></td><td>$</td><td>2.5</td><td>100</td><td>%</td></tr>
<tr><td>2</td><td></td><td>First Lien Term Loan Claims</td><td></td><td>Impaired</td><td></td><td>$</td><td>1,234.5<sup>4</sup></td><td>42 - 55</td><td>%</td></tr>
<tr><td></td><td></td><td></td><td></td><td>Each holder of an Allowed First Lien Claim receives its Pro Rata share of 95% of the New Equity, see Class 3</td><td></td><td></td><td></td><td></td><td></td></tr>
<tr><td>3</td><td></td><td>General Unsecured Claims</td><td></td><td>Impaired</td><td></td><td>$</td><td>310</td><td>0</td><td>%</td></tr>
<tr><td>4</td><td></td><td>Existing Equity Interests</td><td></td><td>Impaired</td><td></td><td></td><td>N/A</td><td>N/A</td><td></td></tr>
</table></body></html>"""


def test_parse_summary_table_grid_units_footnotes_and_continuations():
    recs = {r["class"]: r for r in P.parse_document(SUMMARY)}
    assert set(recs) == {"1", "2", "3", "4"}
    assert recs["2"]["recovery_low"] == 0.42 and recs["2"]["recovery_high"] == 0.55  # prose with '95%' in treatment does not leak
    assert recs["2"]["claim_amount"] == 1234.5e6                                       # 'in millions', footnote <sup>4</sup> dropped
    assert recs["2"]["bucket"] == "first_lien" and recs["2"]["impaired"] is True
    assert recs["1"]["impaired"] is False and recs["1"]["recovery_low"] == 1.0
    assert recs["3"]["recovery_high"] == 0.0
    assert recs["4"]["recovery_low"] is None
    assert all(r["scenario"] == "plan" for r in recs.values())


def test_liquidation_analysis_is_flagged_chapter7():
    html = SUMMARY.replace("Projected Recovery Under the Plan", "Chapter 7 Liquidation Recovery")
    assert {r["scenario"] for r in P.parse_document(html)} == {"chapter7"}


def test_table_without_recovery_header_is_ignored():
    html = "<table><tr><td>Class</td><td>Claim</td><td>Voting</td></tr><tr><td>1</td><td>Other Secured Claims</td><td>No</td></tr></table>"
    assert P.parse_document(html) == []


def test_cases_split_on_long_gaps():
    docs = pd.DataFrame({"cik": ["1", "1", "1", "2"], "file_date": ["2015-01-01", "2015-06-01", "2019-03-01", "2020-01-01"]})
    c = P.EdgarPlans.assign_cases(docs)
    assert c.iloc[0] == c.iloc[1] and c.iloc[2] != c.iloc[1] and c.iloc[3].startswith("2:")


TEXT_DOC = """
                  SUMMARY OF CLASSIFICATION AND TREATMENT
                                                              ESTIMATED
CLASS   DESCRIPTION                       STATUS              RECOVERY
-----   -----------                       ------              --------
1       Priority Claims                   Unimpaired             100%
2       Bank Lender Claims                Impaired             61% - 68%
3       General Unsecured Claims          Impaired                 4%
4       Old Common Stock                  Impaired                 0%
"""


def test_plain_text_exhibit():
    recs = {r["class"]: r for r in P.parse_document(TEXT_DOC)}
    assert set(recs) == {"1", "2", "3", "4"}
    assert (recs["2"]["recovery_low"], recs["2"]["recovery_high"]) == (0.61, 0.68)
    assert recs["2"]["bucket"] == "first_lien" and recs["2"]["impaired"] is True
    assert recs["1"]["impaired"] is False and recs["4"]["bucket"] == "equity"
