import pandas as pd

from corpcredit.models import mslp_match as M
from corpcredit.sources.courtlistener_bk import court_state, norm_name


def test_norm_name_and_court_state():
    assert norm_name("In re: Emagine Holdings, LLC, et al., Debtors.") == "emagine holdings"
    assert norm_name("G2 Mobile Structures, L.L.C.") == "g2 mobile structures"
    assert norm_name("Smith & Sons Co.") == "smith and sons"
    assert court_state("cacb") == "CA" and court_state("deb") == "DE" and court_state("txsb") == "TX"


def test_split_co_borrowers():
    assert M.split_borrowers("1. Custom Silicon Solutions, Inc.\n2. Chronicle Holdings LLC", "1. CA\n2. NV") == [
        ("Custom Silicon Solutions, Inc.", "CA"), ("Chronicle Holdings LLC", "NV")]
    assert M.split_borrowers("Captivate, LLC", "NY") == [("Captivate, LLC", "NY")]


def test_score_state_venue_and_generic_names():
    assert M.score("emagine entertainment", "MI", "emagine entertainment", "mieb", "exact") == 0.95   # same state
    assert M.score("emagine entertainment", "MI", "emagine entertainment", "deb", "exact") == 0.80   # national venue: neutral
    assert M.score("emagine entertainment", "MI", "emagine entertainment", "cacb", "exact") == 0.50  # other state, not a venue
    assert M.score("premier services", "TX", "premier services", "flsb", "exact") < 0.5            # generic name elsewhere
    assert M.name_quality("premier services") == "generic" and M.name_quality("g2 mobile structures") == "ok"


def test_match_end_to_end():
    mslp = pd.DataFrame({"loan_id": ["a", "b", "c"], "borrower_name": ["G2 Mobile Structures, LLC", "Captivate, LLC", "Old Corp Inc."],
                         "state": ["NC", "NY", "OH"], "origination_date": pd.to_datetime(["2020-09-01"] * 3), "original_amount": [3e6, 15e6, 5e6]})
    filings = pd.DataFrame({"norm_name": ["g2 mobile structures", "captivate", "old corp"], "court": ["ncmb", "cacb", "ohnb"],
                            "event_date": pd.to_datetime(["2022-05-01", "2021-01-01", "2019-01-01"]),
                            "borrower_name": ["G2 Mobile Structures LLC", "Captivate LLC", "Old Corp"], "src": "courtlistener", "ref": ""})
    c = M.match(mslp, filings)
    best = c.drop_duplicates("loan_id").set_index("loan_id")["score"]
    assert best["a"] == 0.95          # exact + same state
    assert best["b"] < 0.75           # one-word name in another state's court: not accepted
    assert "c" not in best.index      # filed before origination


def test_rarity_based_name_quality_and_professional_forms():
    df = {"decurtis": 3, "transportation": 303, "management": 1077, "services": 2056, "pine": 79, "gate": 25, "renewables": 22}
    assert M.name_quality("decurtis", df) == "ok"                               # coined single word
    assert M.name_quality("pine gate renewables", df) == "ok"
    assert M.name_quality("transportation management services", df) == "generic"
    assert M.legal_form("Wilson & Associates, PLLC") == "pllc" and M.legal_form("Neighborhood Radiology Services, P.C.") == "pc"
    # same name, professional firm vs LLC in a venue court: not accepted
    assert M.score("wilson associates", "AR", "wilson associates", "deb", "exact", {"wilson": 40, "associates": 900}, "pllc", "llc") < 0.75
    # distinctive name filed in a national venue: accepted
    assert M.score("pine gate renewables", "NC", "pine gate renewables", "txsb", "exact", df) >= 0.75


def test_mslp_dates_parse_with_mixed_formats():
    import pandas as pd
    s = pd.Series(["2020-07-01 00:00:00", "7/14/2020", "2020-08-03"])
    assert pd.to_datetime(s, errors="coerce", format="mixed").notna().all()
