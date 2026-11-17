"""ABF collateral satellites and the NY Fed household-debt source (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.data.nyfed_hhdc import NYFedHouseholdDebtSource, parse_report
from macrobot.models.credit.abf_collateral import (
    ABFCollateralConfig,
    ABFCollateralModel,
    AssetClassSpec,
)


def test_reproduction():
    assert ABFCollateralModel().reproduce().passed


def _panel(n_q: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    idx = pd.date_range("1996-03-31", periods=n_q, freq="QE")
    d_u = pd.Series(rng.normal(0, 1, n_q), index=idx)
    return pd.DataFrame({
        "d_u": d_u,
        "d_cyclical": 0.5 * d_u + rng.normal(0, 0.1, n_q),
        "d_noise": rng.normal(0, 1, n_q),
    })


def test_low_r2_equation_is_reported_but_not_usable():
    cfg = ABFCollateralConfig(classes=(
        AssetClassSpec("cyc", "Cyclical", "loss", "d_cyclical", ("d_u",), "m", "fred:X"),
        AssetClassSpec("flat", "Flat", "loss", "d_noise", ("d_u",), "m", "fred:Y"),
    ))
    m = ABFCollateralModel(cfg).fit(Panel(frame=_panel(), source="synthetic"))
    assert m.fits["cyc"].coefs["d_u"] == pytest.approx(0.5, abs=0.05)
    assert m.usable("cyc") and not m.usable("flat")
    rows = m.forecast().frame.set_index("variable")["point"]
    assert rows["abf_cyc_usable"] == 1.0 and rows["abf_flat_usable"] == 0.0
    assert "abf_flat_d_u" in rows and rows["abf_cyc_t_d_u"] > 10


def test_class_specific_exclusion_window():
    frame = _panel()
    gap = (frame.index >= "2020-04-01") & (frame.index <= "2025-12-31")
    frame.loc[gap, "d_cyclical"] = -5.0 * frame.loc[gap, "d_u"].abs() - 3.0   # reporting artefact
    from datetime import date
    spec = dict(key="s", label="S", kind="loss", target="d_cyclical", regressors=("d_u",),
                measure="m", source="nyfed:Z")
    with_gap = ABFCollateralModel(ABFCollateralConfig(classes=(
        AssetClassSpec(**spec, exclude=None),))).fit(Panel(frame=frame, source="s"))
    without = ABFCollateralModel(ABFCollateralConfig(classes=(
        AssetClassSpec(**spec, exclude=(date(2020, 4, 1), date(2025, 12, 31))),
    ))).fit(Panel(frame=frame, source="s"))
    assert without.fits["s"].coefs["d_u"] == pytest.approx(0.5, abs=0.05)
    assert without.fits["s"].r2 > with_gap.fits["s"].r2


def _workbook(path) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Page 14 Data"
    ws.append(["New Seriously Delinquent* Balances by Loan Type"])
    ws.append(["Percent"])
    ws.append(["*90 or more days", None, None, None, "Source: New York Fed"])
    ws.append(["Return to Table of Contents"])
    ws.append([None, "AUTO", "CC", "MORTGAGE", "HELOC", "STUDENT LOAN", "OTHER", "ALL"])
    ws.append(["03:Q1", 2.2, 8.3, 1.4, 0.8, None, 4.8, 2.5])
    ws.append(["03:Q2", 2.3, 8.4, 1.5, 0.8, 6.0, 5.0, 2.6])
    ws2 = wb.create_sheet("Page 12 Data")
    ws2.append(["Percent of Balance 90+ Days Delinquent by Loan Type"])
    ws2.append(["Percent"])
    ws2.append(["Return to Table of Contents"])
    ws2.append([None, "MORTGAGE", "HELOC", "AUTO", "CC", "STUDENT LOAN", "OTHER", "ALL"])
    ws2.append(["03:Q1", 1.2, 0.35, 2.3, 8.8, 6.1, 7.2, 2.6])
    wb.create_sheet("Page 3 Data").append(["Total Debt Balance"])
    wb.save(path)


def test_household_debt_report_parses_and_serves_from_cache(tmp_path):
    cache = tmp_path / "nyfed_hhdc"
    cache.mkdir()
    _workbook(cache / "HHD_C_Report_2026Q3.xlsx")
    frame = parse_report(cache / "HHD_C_Report_2026Q3.xlsx")
    assert frame.loc["2003-06-30", "HHDC_NEW90_STUDENT"] == 6.0
    assert np.isnan(frame.loc["2003-03-31", "HHDC_NEW90_STUDENT"])
    assert frame.loc["2003-03-31", "HHDC_DQ90_AUTO"] == 2.3

    src = NYFedHouseholdDebtSource(cache_dir=tmp_path, cache_ttl_hours=1e9)
    src._download = lambda *a: pytest.fail("network call in test")   # type: ignore[method-assign]
    auto = src.get_series("HHDC_NEW90_AUTO")
    assert list(auto.values) == [2.2, 2.3] and auto.source == "nyfed_hhdc"
    assert "reporting_gap" in src.get_series("HHDC_NEW90_STUDENT").meta
