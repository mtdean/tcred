from corpcredit.sources.edgar_covenants import extract_covenants


def one(text):
    c = extract_covenants(text)
    assert len(c) == 1, c
    return c[0]


def test_leverage_max_with_step_downs():
    c = one("Section 7.11 Financial Covenants. (a) Consolidated Total Net Leverage Ratio. The Borrower shall not permit the Consolidated Total Net "
            "Leverage Ratio as of the last day of any fiscal quarter to be greater than (i) for the fiscal quarters ending on or before June 30, 2026, "
            "4.75 to 1.00 and (ii) thereafter, 4.50 to 1.00.")
    assert (c["covenant_type"], c["comparator"], c["threshold"], c["schedule"], c["springing"]) == ("net_leverage", "max", 4.75, [4.75, 4.5], False)


def test_coverage_min_and_fixed_charge():
    c = one("The Loan Parties shall not permit the Consolidated Fixed Charge Coverage Ratio, calculated at the end of each fiscal quarter, to be less than 1.10 to 1.00.")
    assert (c["covenant_type"], c["comparator"], c["threshold"]) == ("fixed_charge_coverage", "min", 1.1)
    c = one("The Borrower shall maintain an Interest Coverage Ratio of at least 3.00:1.00 as of the end of each fiscal quarter.")
    assert (c["covenant_type"], c["comparator"], c["threshold"]) == ("interest_coverage", "min", 3.0)


def test_springing_and_revolver_only():
    c = one("Solely with respect to the Revolving Facility, on any Test Date on which the aggregate Revolving Credit Exposure exceeds 35% of the aggregate "
            "Revolving Credit Commitments, the Borrower shall not permit the First Lien Net Leverage Ratio to exceed 6.25 to 1.00.")
    assert c["covenant_type"] == "first_lien_leverage" and c["springing"] and c["applies_to"] == "revolver"
    c = one("Except with the written consent of the Required Revolving Credit Lenders, the Borrower shall not permit the Consolidated Total Leverage Ratio "
            "as of the last day of any Test Period to be greater than 3.50 to 1.00.")
    assert c["applies_to"] == "revolver" and not c["springing"]


def test_percent_leverage_and_liquidity():
    c = one("The Parent and the Borrower shall not permit the Leverage Ratio to exceed sixty percent (60%) at any time.")
    assert (c["units"], c["threshold"]) == ("percent", 60.0)
    c = one("The Borrower shall maintain Liquidity of not less than $25,000,000 at all times.")
    assert (c["covenant_type"], c["comparator"], c["units"], c["threshold"]) == ("min_liquidity", "min", "usd", 25e6)
