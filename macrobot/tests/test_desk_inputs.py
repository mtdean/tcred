"""Desk inputs: private spread marks and the user's own deals (offline)."""
from __future__ import annotations

import pytest

from macrobot.config import SETTINGS

DEALS = """# desk deals
deal_key,label,asset_class,kind,rating,multiple,base_loss_pct,wal_years,revolving,stress_beta,extension_risk,hedge_ratio,oil_weight,opex_share,cash_trap_dscr,note
desk_auto_1,Desk auto 1,auto,loss_multiple,A,3.1,1.2,2.1,false,1.3,low,,,,,
desk_auto_1,Desk auto 1,auto,loss_multiple,AAA,5.4,1.2,2.1,false,1.3,low,,,,,
desk_pdp_1,Desk PDP 1,oil,dscr,BBB,1.7,,4,false,,medium,0.8,0.6,0.3,1.3,
"""
SPREADS = """structure,rating,spread_bp,coupon,as_of,source
desk_auto_1,AAA,55,fixed,2026-12-16,desk
desk_auto_1,A,95,fixed,2026-12-16,desk
desk_pdp_1,BBB,310,fixed,2026-12-16,desk
auto_prime,AAA,48,fixed,2026-12-16,desk
"""


@pytest.fixture
def desk_dir():
    d = SETTINGS.desk_private_dir           # an empty temp dir (conftest)
    (d / "abf_deals.csv").write_text(DEALS)
    (d / "abf_spreads.csv").write_text(SPREADS)
    return d


def test_no_private_files_means_generic_only():
    from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES, AbfStructureConfig
    from macrobot.synthesis.desk_inputs import check_desk_inputs, load_desk_deals

    assert load_desk_deals() == ()
    assert AbfStructureConfig().structures == GENERIC_STRUCTURES
    assert check_desk_inputs() == []


def test_desk_deals_are_parsed_and_added(desk_dir):
    from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES, AbfStructureConfig
    from macrobot.synthesis.desk_inputs import check_desk_inputs, load_desk_deals

    deals = {s.key: s for s in load_desk_deals()}
    auto = deals["desk_auto_1"]
    assert [t.rating for t in auto.tranches] == ["AAA", "A"]      # senior first
    assert auto.tranches[0].multiple == pytest.approx(5.4)
    assert auto.stress_beta == pytest.approx(1.3) and not auto.revolving
    pdp = deals["desk_pdp_1"]
    assert pdp.kind == "dscr" and pdp.hedge_ratio == pytest.approx(0.8)
    assert len(AbfStructureConfig().structures) == len(GENERIC_STRUCTURES) + 2
    assert check_desk_inputs() == []


def test_private_marks_override_and_extend_generic(desk_dir):
    from macrobot.synthesis.abf_playbook import PlaybookConfig, load_spreads

    by = {(m.structure, m.rating): m for m in load_spreads()}
    assert by[("auto_prime", "AAA")].spread_bp == 48 and by[("auto_prime", "AAA")].source == "desk"
    assert by[("auto_prime", "A")].source == "generic"           # untouched rows stay
    assert by[("desk_auto_1", "AAA")].spread_bp == 55
    assert PlaybookConfig().extension_risk["desk_pdp_1"] == "medium"


@pytest.mark.parametrize("bad, needle", [
    ("desk_x,X,auto,loss_multiple,A,0.9,1,2,false,,,,,,,", "multiple must be > 1"),
    ("desk_x,X,aircraft,loss_multiple,A,2,1,2,false,,,,,,,", "asset_class 'aircraft'"),
    ("desk_x,X,auto,loss_multiple,A+,2,1,2,false,,,,,,,", "rating 'A+'"),
    ("auto_prime,X,auto,loss_multiple,A,2,1,2,false,,,,,,,", "reuses a generic"),
    ("desk_auto_1,Desk auto 1,auto,loss_multiple,BBB,2,9.9,2.1,false,1.3,low,,,,,",
     "disagrees with its earlier rows on base_loss_pct"),
    ("desk_x,X,auto,loss_multiple,A,2,,2,false,,,,,,,", "base_loss_pct must be > 0"),
])
def test_bad_deal_rows_are_reported(desk_dir, bad, needle):
    from macrobot.synthesis.desk_inputs import DeskInputError, check_desk_inputs, load_desk_deals

    (desk_dir / "abf_deals.csv").write_text(DEALS + bad + "\n")
    assert any(needle in p for p in check_desk_inputs()), check_desk_inputs()
    with pytest.raises(DeskInputError, match="abf_deals.csv"):
        load_desk_deals()


def test_bad_deals_file_falls_back_to_generic_with_warning(desk_dir):
    from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES, AbfStructureConfig

    (desk_dir / "abf_deals.csv").write_text(DEALS + "desk_x,X,auto,swap,A,2,1,2,,,,,,,,\n")
    with pytest.warns(UserWarning, match="desk deals ignored"):
        assert AbfStructureConfig().structures == GENERIC_STRUCTURES


def test_unmatched_and_missing_marks_are_reported(desk_dir):
    from macrobot.synthesis.desk_inputs import check_desk_inputs

    (desk_dir / "abf_spreads.csv").write_text(
        "structure,rating,spread_bp,coupon\ndesk_auto_1,AAA,55,fixed\nnope,AAA,10,fixed\n")
    probs = check_desk_inputs()
    assert any("nope AAA has no matching tranche" in p for p in probs)
    assert any("no mark for desk deal desk_auto_1 A " in p for p in probs)
    assert any("desk_pdp_1 BBB" in p for p in probs)



def test_committed_template_is_valid(tmp_path):
    from macrobot.synthesis.desk_inputs import check_desk_inputs, load_desk_deals

    src = SETTINGS.repo_root / "data" / "desk" / "abf_deals.example.csv"
    (tmp_path / "abf_deals.csv").write_text(src.read_text())
    (tmp_path / "abf_spreads.csv").write_text(
        "structure,rating,spread_bp,coupon\n"
        + "".join(f"{s.key},{t.rating},100,fixed\n"
                  for s in load_desk_deals(tmp_path) for t in s.tranches))
    assert check_desk_inputs(tmp_path) == []
    assert len(load_desk_deals(tmp_path)) == 2
