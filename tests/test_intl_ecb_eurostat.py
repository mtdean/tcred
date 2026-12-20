"""ECB (SUP NPL ratios, BLS standards) and Eurostat (bankruptcy index) sources, offline."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from macrobot.data.intl import ecb, eurostat

FIX = Path(__file__).parent / "fixtures" / "intl"
Q2, Q3, Q4 = pd.Timestamp("2026-06-30"), pd.Timestamp("2026-09-30"), pd.Timestamp("2026-12-31")


@pytest.fixture
def ecb_source(tmp_path, monkeypatch):
    s = ecb.ECBSource(cache_dir=tmp_path)
    monkeypatch.setattr(s, "_download", lambda name: (FIX / f"ecb_{name}.csv").read_bytes())
    return s


def test_sup_npl_by_counterparty_and_banking_union_as_xm(ecb_source):
    ids = set(ecb_source.tidy()["series_id"])
    assert {"ECB_NPL_NFC_XM", "ECB_NPL_HH_XM", "ECB_NPL_CONSUMER_IT"} <= ids
    assert "ECB_NPL_MORTGAGE_IT" not in ids  # I7006 is only defined for households
    s = ecb_source.get_series("ECB_NPL_HH_XM")
    assert s.values.to_dict() == {Q2: 2.10} and s.meta["sector"] == "HH"


def test_bls_uses_weighted_net_for_euro_area_and_net_for_countries(ecb_source):
    assert ecb_source.get_series("ECB_BLS_STD_NFC_XM").values.to_dict() == {Q4: 8.55}
    assert ecb_source.get_series("ECB_BLS_STD_MORTGAGE_DE").values.to_dict() == {Q4: -3.7}
    ids = set(ecb_source.tidy()["series_id"])
    assert "ECB_BLS_STD_CONSUMER_DE" not in ids  # item O for households is not the standards row


def test_eurostat_jsonstat_parsing_and_geo_codes(tmp_path, monkeypatch):
    s = eurostat.EurostatSource(cache_dir=tmp_path)
    monkeypatch.setattr(s, "_download", lambda: (FIX / "estat_sts_rb_q.json").read_bytes())
    t = s.tidy()
    assert set(t["country"]) == {"XM", "GR"}  # EU27 aggregate dropped, EL -> GR
    assert s.get_series("ESTAT_BANKRUPTCY_IDX_GR").values.to_dict() == {Q2: 140.0, Q3: 141.0}
    assert s.get_series("ESTAT_REGISTRATION_IDX_XM").values.to_dict() == {Q2: 101.0, Q3: 102.0}
    assert s.get_series("ESTAT_BANKRUPTCY_IDX_XM").values.to_dict() == {Q2: 130.5, Q3: 128.0}
