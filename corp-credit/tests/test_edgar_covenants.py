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


def test_permit_items_and_metric_first_sentences():
    c = one("7.11 Financial Covenants. (a) Consolidated Interest Coverage Ratio. Permit the Consolidated Interest Coverage Ratio as of the end of any period of "
            "four consecutive fiscal quarters of the Borrowers to be less than 3.00 to 1.00.")
    assert (c["covenant_type"], c["comparator"], c["threshold"]) == ("interest_coverage", "min", 3.0)
    c = one("The Total Net Leverage Ratio as of the last day of any fiscal quarter shall not exceed 4.25 to 1.00.")
    assert (c["covenant_type"], c["comparator"], c["threshold"]) == ("net_leverage", "max", 4.25)


def test_pricing_grid_is_not_a_covenant():
    assert extract_covenants("Applicable Rate Pricing Level Consolidated Leverage Ratio Commitment Fee 1 < 1.0:1.0 0.25% 2 >= 1.0:1.0 but < 1.5:1.0 0.30% "
                             "3 >= 1.5:1.0 0.35%. Total Leverage Ratio: ABR Spread Category 1 <= 1.25 to 1.00 0.75 %") == []


def test_ebitda_to_fixed_charges_is_fccr():
    c = one("The Borrower shall not permit the ratio of Consolidated EBITDA to Consolidated Fixed Charges as of the last day of any fiscal quarter to be less than 1.25 to 1.00.")
    assert c["covenant_type"] == "fixed_charge_coverage"


def test_incurrence_test_is_not_a_maintenance_covenant():
    assert extract_covenants("The Borrower may incur Incremental Term Loans so long as, after giving pro forma effect thereto, the Borrower shall not permit the "
                             "Secured Leverage Ratio to exceed 4.25 to 1.00.") == []


def test_items_under_financial_covenants_heading():
    c = extract_covenants("7.11 Financial Covenants. (a) Fixed Charge Coverage Ratio. Permit on a consolidated basis the Fixed Charge Coverage Ratio to be less "
                          "than 2.00 to 1.0. (b) Total Lease Adjusted Leverage Ratio. Permit the Total Lease Adjusted Leverage Ratio at any time to be greater than 4.50 to 1.0")
    assert {(x["covenant_type"], x["comparator"], x["threshold"]) for x in c} == {("fixed_charge_coverage", "min", 2.0), ("total_leverage", "max", 4.5)}
