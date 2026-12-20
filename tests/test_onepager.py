"""models/onepager.py: builds and renders on a small tape without the warehouse."""
from corpcredit.models import onepager
from corpcredit.models.tape import tape_from_dict


def test_onepager_small(tmp_path):
    loans = [{"loan_id": f"L{i}", "borrower": f"B{i}", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e6,
              "spread_bps": 550, "maturity": "2029-12-31", "rating": "B", "industry": f"i{i % 3}"} for i in range(12)]
    doc = onepager.build(tape_from_dict({"as_of": "2026-12-01", "loans": loans}), con=None, sims=200)
    s = {r["scenario"]: r for r in doc["scenarios"]}
    assert s["severe"]["loss_9q"] > s["ttc"]["loss_9q"]
    assert s["severe, all defaults hard"]["loss_9q"] > s["severe"]["loss_9q"]
    assert all(r["default_pa_hard"] <= r["default_pa_broad"] + 1e-12 for r in doc["scenarios"])
    p = onepager.write_html(doc, tmp_path / "o.html", "Test book")
    assert "Scenarios" in p.read_text()
