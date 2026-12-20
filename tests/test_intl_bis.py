"""BIS source: bulk-zip parsing into the tidy international frame (offline fixtures)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from macrobot.data.intl import bis
from macrobot.data.intl.base import TIDY_COLUMNS, period_end

FIX = Path(__file__).parent / "fixtures" / "intl"


def _zip(ds: str) -> bytes:
    """Wrap the fixture CSV (a few real-format rows per dataset) in a zip like the BIS bulk file."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{ds}_csv_flat.csv", (FIX / f"bis_{ds}.csv").read_text())
    return buf.getvalue()


@pytest.fixture
def source(tmp_path, monkeypatch):
    s = bis.BISSource(cache_dir=tmp_path)
    monkeypatch.setattr(s, "_download", _zip)
    return s


def test_period_end_handles_quarters_months_years():
    out = period_end(pd.Series(["2026-Q2", "2026-05", "2025", "2024-03-15"]))
    assert list(out) == [pd.Timestamp("2026-06-30"), pd.Timestamp("2026-05-31"),
                         pd.Timestamp("2025-12-31"), pd.Timestamp("2024-03-15")]


def test_tidy_has_the_shared_columns_and_ids(source):
    t = source.tidy()
    assert list(t.columns) == TIDY_COLUMNS
    ids = set(t["series_id"])
    assert {"BIS_CREDIT_GDP_HH_GB", "BIS_CREDIT_GDP_NFC_GB", "BIS_BANKCREDIT_GDP_PNFS_GB",
            "BIS_DSR_NFC_US", "BIS_DSR_HH_US", "BIS_CREDIT_GAP_PNFS_CN",
            "BIS_CREDIT_RATIO_PNFS_CN", "BIS_HPI_REAL_YOY_DE", "BIS_HPI_NOMINAL_DE"} <= ids
    # government credit, USD units and unadjusted rows are dropped
    assert not any("_G_" in i for i in ids)
    assert not [i for i in ids if i.startswith("BIS_CREDIT_XDC")]


def test_values_sectors_and_units(source):
    s = source.get_series("BIS_CREDIT_GDP_HH_GB")
    assert s.values.to_dict() == {pd.Timestamp("2026-03-31"): 78.5,
                                  pd.Timestamp("2026-06-30"): 78.1}
    assert s.meta == {"country": "GB", "sector": "HH", "concept": "credit_gdp", "unit": "pct_gdp"}
    cat = source.catalog().set_index("series_id")
    assert cat.loc["BIS_DSR_NFC_US", "sector"] == "NFC"
    assert cat.loc["BIS_DSR_NFC_US", "unit"] == "pct"
    assert cat.loc["BIS_CREDIT_GAP_PNFS_CN", "concept"] == "credit_gap"
    assert cat.loc["BIS_HPI_REAL_YOY_DE", "unit"] == "pct"
    assert cat.loc["BIS_HPI_NOMINAL_DE", "unit"] == "index"


def test_unknown_series_raises(source):
    with pytest.raises(KeyError):
        source.get_series("BIS_DSR_HH_ZZ")


def test_failed_refresh_serves_cached_copy(tmp_path, monkeypatch):
    s = bis.BISSource(cache_dir=tmp_path, cache_ttl_hours=0.0)
    monkeypatch.setattr(s, "_download", _zip)
    s.tidy()

    def boom(ds: str) -> bytes:
        raise ConnectionError("offline")

    s2 = bis.BISSource(cache_dir=tmp_path, cache_ttl_hours=0.0)
    monkeypatch.setattr(s2, "_download", boom)
    assert "BIS_DSR_NFC_US" in set(s2.tidy()["series_id"])
