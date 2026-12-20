"""models/tape_check.py: PD source, defaults and problem flags; template + identity map import."""
from pathlib import Path

from corpcredit.models import tape_check
from corpcredit.models.tape import tape_from_dict
from corpcredit.models.tape_import import build_tape

ROOT = Path(__file__).resolve().parents[1]


def test_check_flags_and_sources():
    doc = {"as_of": "2026-12-01", "loans": [
        {"loan_id": "1", "borrower": "Acme Inc", "facility_type": "term_loan", "lien": "first", "par": 1e7, "spread_bps": 5.5, "maturity": "2029-01-01", "rating": "B"},
        {"loan_id": "2", "borrower": "ACME, INC.", "facility_type": "revolver", "lien": "first", "par": 2e6, "spread_bps": 550, "maturity": "2029-01-01",
         "financials": {"leverage": 5.0}, "pik_bps": 200, "overrides": {"price": 85}},
        {"loan_id": "3", "borrower": "Old Co", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 500, "maturity": "2026-06-01"}]}
    d = tape_check.check(tape_from_dict(doc))
    assert d["pd_source"] == {"rating": 1, "fundamentals": 1, "segment default (no rating / financials)": 1}
    txt = " ".join(d["problems"]["hard"] + d["problems"]["soft"])
    assert "mature on or before" in txt and "percent?" in txt and "spelled more than one way" in txt and "bad PIK" in txt
    assert d["assumptions"]["revolver_ddtl_ccf_default"] == 1


def test_template_imports_with_identity_map():
    doc = build_tape(ROOT / "examples" / "tape_template.csv", ROOT / "config" / "tape_map.template.json")
    t = tape_from_dict(doc)
    assert t.n == 2 and t.loans["covenant_lite"].eq(False).all() and t.loans["price"].iloc[0] == 99.5
