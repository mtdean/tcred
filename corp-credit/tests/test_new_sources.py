import pandas as pd

from corpcredit.sources import cdfi, ssbci


def test_cdfi_column_mapping_across_release_vintages():
    new = ["org_id", "trans_id", "original_loan_investment_amount_", "loan_status__c", "investee_type__c", "interest_rate__c", "term_in_months__c", "date_originated__c"]
    old = ["org_id", "trans_id", "originalamount", "loanclosedstatus", "investeetype", "originalinterestrate", "originalterm", "dateclosed"]
    for cols in (new, old):
        assert cdfi._col(cols, "original_loan_investment_amount", "originalamount") in ("original_loan_investment_amount_", "originalamount")
        assert cdfi._col(cols, "loan_status", "loanclosedstatus", "loanstatus", "status") in ("loan_status__c", "loanclosedstatus")
        assert cdfi._col(cols, "investee_type", "investeetype") in ("investee_type__c", "investeetype")
        assert cdfi._col(cols, "term_in_months", "originalterm", "term") in ("term_in_months__c", "originalterm")
    assert cdfi._col(["org_id"], "loan_status", "loanclosedstatus") is None


def test_cdfi_status_map_covers_release_values():
    for v in ("ACTIVE", "CLOSED", "SOLD", "CHARGEDOFF", "RESTRUCT", "REFIN"):
        assert v in cdfi.STATUS_MAP
    assert cdfi.EVENT_OF["charged_off"] == "charge_off"


def test_ssbci_num_parser_strips_currency():
    assert ssbci._num(["$1,250,000", "3.5%", None, "abc"]).tolist()[:2] == [1250000.0, 3.5]
    assert pd.isna(ssbci._num(["abc"]).iloc[0])
