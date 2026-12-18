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
