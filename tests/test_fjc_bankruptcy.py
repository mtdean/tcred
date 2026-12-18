from corpcredit.sources import fjc_bankruptcy as F
from corpcredit.sources.courtlistener_bk import fjc_join_key


def test_business_filter_and_bands():
    assert F.is_business("u", "b") and F.is_business("p", "c") and F.is_business("n", "b")
    assert not F.is_business("i", "b") and not F.is_business("i", "c") and not F.is_business("", "b")
    assert F.band_low("E") == 1e6 and F.band_low("F") == 1e7 and F.band_low("H") == 1e8 and F.band_low("0") is None


def test_courtlistener_docket_to_fjc_key():
    assert fjc_join_key("3E", "1:23-bk-10123") == "3E:2310123"
    assert fjc_join_key("3E", "23-10123") == "3E:2310123"
    assert fjc_join_key("70", "8:20-bk-03456-CED") == "70:2003456"
    assert fjc_join_key(None, "23-10123") is None and fjc_join_key("3E", "no docket") is None
