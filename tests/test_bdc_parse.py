from corpcredit.sources import bdc


def test_pipe_style():
    b, f = bdc._split_identifier("North Haven Fairway Buyer, LLC and Fairway Lawns, LLC | First lien senior secured revolving loan")
    assert b.startswith("North Haven Fairway Buyer")
    assert bdc._facility(f) == ("revolver", "first")


def test_keyed_style_goldman():
    t = "Investment 1st Lien/Senior Secured Debt 103.97% AssuredPartners, Inc. Industry Insurance Reference Rate and Spread S + 3.50% Maturity 02/12/27"
    b, f = bdc._split_identifier(t)
    assert b == "AssuredPartners, Inc"
    assert bdc._facility(f) == ("term_loan", "first")
    assert bdc.INDUSTRY_RE.search(t).group("i").strip() == "Insurance"
    assert bdc.MATURITY_RE.search(t).group(1) == "02/12/27"
    assert bdc.SPREAD_RE.search(t).group(1) == "3.50"


def test_fskkr_comma_style():
    b, ind = bdc._split_identifier("Amerivet Partners Management Inc,Health Care Equipment & Services,2")
    assert b == "Amerivet Partners Management Inc" and ind == "Health Care Equipment & Services"


def test_facility_classes():
    assert bdc._facility("Second lien senior secured loan") == ("second_lien", "second")
    assert bdc._facility("Delayed draw term loan") == ("ddtl", "first") or bdc._facility("Delayed draw term loan")[0] == "ddtl"
    assert bdc._facility("Class A common units")[0] == "equity"
    assert bdc._facility("Senior subordinated notes") == ("bond", "subordinated")


# ---------------------------------------------------------------- non-accrual from XBRL footnotes / company tags
import pandas as _pd  # noqa: E402

from corpcredit.sources import bdc as _B  # noqa: E402


def test_footnote_nonaccrual_positive_negative_and_dates():
    ok, d = _B.footnote_nonaccrual("Loan was on non-accrual status as of June 30, 2026. | Investments include Payment-in-Kind Interest.")
    assert ok and d == [_pd.Timestamp("2026-06-30")]
    assert _B.footnote_nonaccrual("Non-accrual investment.")[0]
    assert _B.footnote_nonaccrual("The investment is on non-accrual status. See Note 2.")[0]
    assert not _B.footnote_nonaccrual("As of June 30, 2026, the Company had no portfolio company investments on non-accrual status.")[0]
    assert not _B.footnote_nonaccrual("The interest rate on the below list of investments, which excludes those on non-accrual, contains a PIK provision.")[0]
    assert not _B.footnote_nonaccrual("All funded debt investments are income-producing. As of June 30, 2026, there were no investments that were on a non-accrual status.")[0]
    assert not _B.footnote_nonaccrual("Investments include Payment-in-Kind Interest.")[0]


def test_company_measure_mapping():
    assert _B.company_measure("PercentageOfNonAccrualInvestmentAtFairValue", "pure") == "pct_fv"
    assert _B.company_measure("LoansNonAccrualStatusCostPercentage", "pure") == "pct_cost"
    assert _B.company_measure("InvestmentOwnedNonaccrualAmortizedCost", "USD") == "cost"
    assert _B.company_measure("FairValueOptionLoansHeldAsAssetsAggregateAmountInNonaccrualStatus", "USD") == "fv"
    assert _B.company_measure("InvestmentOwnedNonaccrualNumberOfLoans", "loan") == "count"
    assert _B.company_measure("InvestmentOwnedAtFairValueNonaccrualAdditions", "USD") is None
