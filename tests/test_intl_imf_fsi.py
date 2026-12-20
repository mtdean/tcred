"""IMF FSI source: SDMX-JSON parsing, ISO3 → ISO2 mapping, tidy ids (offline fixture)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from macrobot.data.intl import imf_fsi
from macrobot.data.intl.countries import to_iso2

FIX = Path(__file__).parent / "fixtures" / "intl" / "imf_fsic_npl.json"


def test_parse_sdmx_json_reads_series_and_skips_nulls():
    df = imf_fsi.parse_sdmx_json(FIX.read_bytes())
    assert len(df) == 4  # the BRA 2026-Q1 null is skipped
    gb = df[df["iso3"] == "GBR"].set_index("period")["value"].to_dict()
    assert gb == {"2026-Q2": 0.86, "2026-Q1": 0.90}


@pytest.fixture
def source(tmp_path, monkeypatch):
    s = imf_fsi.IMFFSISource(cache_dir=tmp_path)

    def fake(ind: str) -> bytes:
        if ind != "AQ12_CFSI_PT":
            raise ConnectionError("not in fixture")
        return FIX.read_bytes()

    monkeypatch.setattr(s, "_download", fake)
    return s


def test_tidy_maps_countries_and_drops_unknown_codes(source):
    t = source.tidy()
    assert set(t["series_id"]) == {"IMF_NPL_RATIO_GB", "IMF_NPL_RATIO_BR"}  # G163 has no ISO2
    s = source.get_series("IMF_NPL_RATIO_GB")
    assert s.values.to_dict() == {pd.Timestamp("2026-03-31"): 0.90,
                                  pd.Timestamp("2026-06-30"): 0.86}
    assert s.meta == {"country": "GB", "sector": "BANKS", "concept": "npl_ratio", "unit": "pct"}


def test_failed_indicators_are_recorded_not_fatal(source):
    source.tidy()
    assert "AQ12_CFSI_PT" not in source.errors
    assert len(source.errors) == len(imf_fsi.INDICATORS) - 1


def test_to_iso2():
    assert to_iso2("GBR") == "GB" and to_iso2("de") == "DE" and to_iso2("EA20") == "XM"
    assert to_iso2("TWN") == "TW" and to_iso2("G163") is None
