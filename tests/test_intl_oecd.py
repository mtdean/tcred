"""OECD source: bankruptcies legal-form choice, unemployment, CLI (offline fixtures)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from macrobot.data.intl import oecd

FIX = Path(__file__).parent / "fixtures" / "intl"


@pytest.fixture
def source(tmp_path, monkeypatch):
    s = oecd.OECDSource(cache_dir=tmp_path)
    monkeypatch.setattr(s, "_download", lambda name: (FIX / f"oecd_{name}.csv").read_bytes())
    return s


def test_bankruptcies_prefer_legal_form_total_and_drop_regions(source):
    t = source.tidy()
    bk = t[t["concept"] == "bankruptcies"]
    assert set(bk["country"]) == {"FR", "GB", "CA"}  # FRB (a region) dropped
    ca = source.get_series("OECD_BANKRUPTCIES_CA").values
    assert ca.to_dict() == {pd.Timestamp("2026-06-30"): 1200.0}  # total, not LL
    gb = source.get_series("OECD_BANKRUPTCIES_GB").values  # only LL reported
    assert gb.iloc[-1] == 6100.0
    fr = source.get_series("OECD_BANKRUPTCIES_FR").values  # seasonally adjusted row ignored
    assert fr.to_dict() == {pd.Timestamp("2026-03-31"): 19501.0,
                            pd.Timestamp("2026-06-30"): 18094.0}


def test_unemployment_and_cli_keep_countries_and_euro_area(source):
    t = source.tidy()
    assert set(t.loc[t["concept"] == "unemployment", "country"]) == {"AU", "XM"}
    assert set(t.loc[t["concept"] == "cli", "country"]) == {"JP"}
    u = source.get_series("OECD_UNEMP_AU")
    assert u.meta["sector"] == "HH" and u.values.index[0] == pd.Timestamp("2026-07-31")
