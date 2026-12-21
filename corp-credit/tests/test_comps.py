"""models/comps.py: sector mapping of free-text BDC industries."""
from corpcredit.models.comps import sector_of


def test_sector_map():
    assert sector_of("Software") == "software"
    assert sector_of("Health Care Providers & Services") == sector_of("Healthcare Technology") == "healthcare"
    assert sector_of("Commercial Services & Supplies") == "business_services"
    assert sector_of("Non-Affiliated Issuer") is None and sector_of("Inc.") is None
    assert sector_of("Widgets of all kinds") == "other"
