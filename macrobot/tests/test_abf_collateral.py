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


# --- consumer segments ---------------------------------------------------------------------

def test_consumer_segment_reproduction():
    from macrobot.models.credit.consumer_segments import ConsumerSegmentModel

    assert ConsumerSegmentModel().reproduce().passed


def test_wrong_signed_price_term_is_dropped_and_refit():
    frame = _panel()
    rng = np.random.default_rng(3)
    frame["h_x"] = -2.0 * frame["d_u"] + rng.normal(0, 0.5, len(frame))
    frame["d_loss"] = 0.5 * frame["d_u"] + 0.05 * frame["h_x"] + rng.normal(0, 0.05, len(frame))
    spec = AssetClassSpec("x", "X", "loss", "d_loss", ("d_u", "h_x"), "m", "fred:X")
    free = ABFCollateralModel(ABFCollateralConfig(classes=(spec,))).fit(
        Panel(frame=frame, source="s"))
    assert free.fits["x"].coefs["h_x"] > 0                   # prices fall → losses fall
    held = ABFCollateralModel(ABFCollateralConfig(
        classes=(spec,), nonpositive_prefixes=("h_",))).fit(Panel(frame=frame, source="s"))
    assert held.fits["x"].coefs["h_x"] == 0.0
    assert held.fits["x"].coefs["d_u"] == pytest.approx(0.4, abs=0.05)   # refit on Δu alone
    assert "abf_x_h_x" in set(held.forecast().frame["variable"])


def test_segment_tables_parse_from_a_workbook(tmp_path):
    import openpyxl

    from macrobot.data.nyfed_hhdc import parse_segments

    wb = openpyxl.Workbook()
    age = wb.active
    age.title = "Page 27 Data"
    age.append(["Transition into Serious Delinquency (90+) for Credit Cards by Age"])
    age.append(["Percent"])
    age.append([None, "18-29", "30-39", "70+", "all"])
    age.append(["24:Q4", 9.0, 7.0, 5.0, 6.5])
    age.append(["25:Q1", 9.5, 7.2, 5.1, 6.8])
    st = wb.create_sheet("Page 38 Data")
    st.append(["Quarterly Transition Rates into 90+ Days Late by State* "])
    st.append(["Percent"])
    st.append([None, "24:Q3", "24:Q4", "25:Q1"])
    st.append(["TX", 3.1, 3.2, 3.3])
    st.append(["US", 2.4, 2.5, 2.6])
    st.append(["Source: New York Fed Consumer Credit Panel/Equifax"])
    path = tmp_path / "HHD_C_Report_2025Q1.xlsx"
    wb.save(path)
    f = parse_segments(path)
    assert f.loc["2025-03-31", "HHDC_AGE_CC_1829"] == 9.5
    assert f.loc["2024-12-31", "HHDC_AGE_CC_70P"] == 5.0
    assert f.loc["2025-03-31", "HHDC_AGE_CC_ALL"] == 6.8
    assert list(f["HHDC_ST_NEW90_TX"].dropna()) == [3.1, 3.2, 3.3]
    assert f.loc["2024-09-30", "HHDC_ST_NEW90_US"] == 2.4


def test_wrong_signed_unemployment_term_is_dropped():
    frame = _panel()
    frame["d_prime"] = -0.3 * frame["d_u"] + np.random.default_rng(5).normal(0, 0.05, len(frame))
    spec = AssetClassSpec("p", "P", "loss", "d_prime", ("d_u",), "m", "fred:X")
    m = ABFCollateralModel(ABFCollateralConfig(
        classes=(spec,), nonnegative_prefixes=("d_u",))).fit(Panel(frame=frame, source="s"))
    assert m.fits["p"].coefs["d_u"] == 0.0 and not m.usable("p")


# --- Philadelphia Fed Consumer Credit Explorer -----------------------------------------

_CCE_PAGE = '''<script>FRBP.extend({data: {
  "regionalDataEndpoint": "/-/media/cce/2026-data/",
  "regions": [{"facets": [
    {"name": "United States", "filename": "us_1_United-States.json", "id": "us_1"},
    {"name": "Texas", "filename": "state_48_Texas.json", "id": "state_48"},
    {"name": "Austin", "filename": "msa_12420_Austin.json", "id": "msa_12420"}]}]}});</script>'''


def _cce_records():
    rows = []
    for qtr, v in (("2025-03-01", 10.0), ("2025-06-01", 10.5)):
        rows.append({"geoid": "48", "bin": "all", "class": "all", "qtr": qtr,
                     "records_n": 5, "auto_dpd90": v, "mort_dpd90": v / 5})
        rows.append({"geoid": "48", "bin": "riskscore", "class": "nonprime", "qtr": qtr,
                     "records_n": 2, "auto_dpd90": v * 2.5})
        rows.append({"geoid": "48", "bin": "race/ethnicity", "class": "Majority Black",
                     "qtr": qtr, "auto_dpd90": 99.0})
    return rows


def test_cce_index_and_region_parse():
    from macrobot.data.phil_cce import parse_index, parse_region

    idx = parse_index(_CCE_PAGE)
    assert idx["endpoint"] == "/-/media/cce/2026-data/"
    assert idx["files"] == {"US": "us_1_United-States.json", "TX": "state_48_Texas.json"}
    f = parse_region(_cce_records(), "TX")
    assert f.loc["2025-06-30", "CCE_TX_ALL_AUTO_DPD90"] == 10.5
    assert f.loc["2025-03-31", "CCE_TX_ALL_MORT_DPD90"] == 2.0
    assert f.loc["2025-03-31", "CCE_TX_SCORE_NONPRIME_AUTO_DPD90"] == 25.0
    assert not any("RECORDS_N" in c for c in f.columns) and f.shape[1] == 3


def test_cce_source_caches_and_survives_a_failed_refresh(tmp_path):
    import json

    from macrobot.data.phil_cce import PAGE, PhilFedCCESource

    calls = []

    class Src(PhilFedCCESource):
        fail = False

        def _get(self, url):
            calls.append(url)
            if self.fail:
                raise OSError("down")
            return (_CCE_PAGE if url == PAGE else json.dumps(_cce_records())).encode()

    src = Src(cache_dir=tmp_path, pause_seconds=0.0)
    s = src.get_series("CCE_TX_SCORE_NONPRIME_AUTO_DPD90")
    assert list(s.values) == [25.0, 26.25] and s.meta["score_model_break"] == "2025-04-01"
    assert calls[-1].endswith("/-/media/cce/2026-data/state_48_Texas.json")
    n = len(calls)
    Src(cache_dir=tmp_path).get_series("CCE_TX_ALL_AUTO_DPD90")     # fresh cache → no network
    assert len(calls) == n
    stale = Src(cache_dir=tmp_path, cache_ttl_hours=0.0)
    stale.fail = True
    assert list(stale.get_series("CCE_TX_ALL_AUTO_DPD90").values) == [10.0, 10.5]
    with pytest.raises(KeyError):
        src.region("ZZ")


# --- consumer early warning ------------------------------------------------------------------

def test_early_warning_reproduction():
    from macrobot.models.credit.consumer_early_warning import ConsumerEarlyWarningModel

    assert ConsumerEarlyWarningModel().reproduce().passed


def _ew_model():
    from macrobot.models.credit.consumer_early_warning import (
        ConsumerEarlyWarningModel,
        EarlyWarningConfig,
        IndicatorSpec,
    )

    rng = np.random.default_rng(2)
    n = 200
    idx = pd.date_range("1970-03-31", periods=n, freq="QE")
    x = pd.Series(np.cumsum(rng.normal(0, 1, n)), index=idx)
    y = 0.5 * x.shift(2).fillna(0.0) + pd.Series(np.cumsum(rng.normal(0, 0.1, n)), index=idx)
    cfg = EarlyWarningConfig(indicators=(
        IndicatorSpec("up", "Up", "sce:A", 1, "g"),
        IndicatorSpec("inv", "Inverse", "sce:B", -1, "g"),      # sign says lower = stress
        IndicatorSpec("wrong", "Wrong sign", "sce:C", -1, "g")), exclude=None)
    frame = pd.DataFrame({"target": y, "up": x, "inv": -x, "wrong": x})
    return ConsumerEarlyWarningModel(cfg).fit(Panel(frame=frame, source="s")), x


def test_early_warning_lead_sign_and_z():
    m, x = _ew_model()
    assert m.fits["up"].lead == 2 and m.fits["up"].leading
    assert m.fits["inv"].leading                               # falls before losses rise
    assert not m.fits["wrong"].leading                         # predictive but wrong-signed
    assert m.fits["up"].z == pytest.approx((x.iloc[-1] - x.mean()) / x.std())
    assert m.fits["inv"].z == pytest.approx(m.fits["up"].z)    # signed so + = stress
    assert np.isfinite(m.fits["up"].implied) and np.isnan(m.fits["wrong"].implied)
    assert m.composite_z == pytest.approx(m.fits["up"].z)
    rows = m.forecast().frame
    hist = rows[rows["variable"] == "ew_up_hist"].sort_values("horizon")
    assert hist["horizon"].max() == 0 and hist["horizon"].min() == -31
    assert hist["point"].iloc[-1] == pytest.approx(x.iloc[-1])


def test_sce_workbook_parse(tmp_path):
    import openpyxl

    from macrobot.data.nyfed_sce import parse_workbook

    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "Delinquency expectations"
    for row in (["Source"], ["Debt delinquency expectations"], [None], [None, "Mean probability"],
                ["202501", 13.0], ["202502", 14.0]):
        a.append(row)
    d = wb.create_sheet("Delinquency expectations Demo")
    for row in (["Source"], ["t"], ["sub"],
                [None, "Age Under 40", "Age 40-60", "Income under 50k", None, None,
                 "Age Under 40"],
                ["202501", 17.0, 14.0, 18.0, None, "202501", 99.0],
                ["202502", 18.0, 15.0, 19.0, None, "202502", 99.0]):
        d.append(row)
    c = wb.create_sheet("Credit availability")
    c.append(["Source"])
    c.append([None, "Year ago", None, None, None, None, "Year ahead"])
    c.append(["202502", 1, 1, 1, 1, 1, 15.0, 30.0, 45.0, 8.0, 2.0])
    path = tmp_path / "sce.xlsx"
    wb.save(path)
    f = parse_workbook(path)
    assert f.loc["2025-02-28", "SCE_DELINQ_ALL"] == 14.0
    assert f.loc["2025-01-31", "SCE_DELINQ_AGE_U40"] == 17.0      # first block, not the 99s
    assert f.loc["2025-02-28", "SCE_DELINQ_INC_U50"] == 19.0
    assert f.loc["2025-02-28", "SCE_CREDIT_HARDER_ALL"] == 35.0   # 15 + 30 − 8 − 2


def test_metro_model_fits_and_skips_missing_files(tmp_path, monkeypatch):
    from macrobot.models.credit.consumer_segments import (
        ConsumerMetroConfig,
        ConsumerMetroModel,
        metro_specs,
    )

    specs = metro_specs({"M100": "Alpha, TX", "M200": "Beta, OH"})
    assert [s.key for s in specs] == ["m100_mort", "m100_auto", "m200_mort", "m200_auto"]
    assert specs[0].regressors == ("d_u", "p_hpi") and specs[1].regressors == ("d_u",)
    frame = _panel()
    frame["p_hpi"] = np.random.default_rng(4).normal(0, 1, len(frame))
    frame["d_m100_mort"] = 0.6 * frame["d_u"] - 0.02 * frame["p_hpi"]
    frame["d_m100_auto"] = 0.3 * frame["d_u"]
    m = ConsumerMetroModel(ConsumerMetroConfig(classes=specs)).fit(
        Panel(frame=frame, source="s"))
    assert set(m.fits) == {"m100_mort", "m100_auto"}              # M200 has no data
    assert m.fits["m100_mort"].coefs["d_u"] == pytest.approx(0.6, abs=0.01)
    assert "metro_m100_auto_d_u" in set(m.forecast().frame["variable"])
