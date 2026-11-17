"""Floating-rate credit view: Pensford curve parsing + coupon/ICR mechanics."""
from __future__ import annotations

import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.data.pensford import FORWARD_ID, PensfordSource
from macrobot.models.credit.floating_rate import FloatingRateConfig, FloatingRateCreditModel


def _curve_panel(rates: list[float]) -> Panel:
    idx = pd.date_range("2026-11-01", periods=len(rates), freq="MS")
    return Panel(frame=pd.DataFrame({"base_rate": rates}, index=idx), source="test")


def test_reproduce_closed_form_matches_monte_carlo():
    assert FloatingRateCreditModel().reproduce().passed


def test_parse_pensford_export_with_preamble_and_decimals():
    # Excel exports carry a title block above the header and quote decimals.
    raw = pd.DataFrame([
        ["Pensford Forward Curve", None, None],
        ["As of 11/17/2026", None, None],
        ["Reset Date", "1M Term SOFR", "Fed Funds"],
        ["2026-12-01", 0.0400, 0.0388],
        ["2027-01-01", 0.0390, 0.0380],
        ["2027-02-01", 0.0381, 0.0371],
    ])
    s = PensfordSource.parse_forward_curve(raw)
    assert s.name == FORWARD_ID
    assert list(s.round(2)) == [4.00, 3.90, 3.81]     # decimals → percent
    assert s.index[0] == pd.Timestamp("2026-12-01")


def test_forward_curve_reads_newest_file(tmp_path):
    d = tmp_path / "pensford"
    d.mkdir()
    pd.DataFrame({"Date": ["2026-12-01", "2027-01-01"],
                  "1M Term SOFR": [4.0, 3.8]}).to_csv(d / "curve.csv", index=False)
    src = PensfordSource(cache_dir=tmp_path, curve_dir=d)
    fc = src.forward_curve()
    assert fc is not None and list(fc.values) == [4.0, 3.8]
    assert PensfordSource(cache_dir=tmp_path, curve_dir=tmp_path / "none").forward_curve() is None


def test_live_rates_parse_and_cache_fallback(tmp_path, monkeypatch):
    payload = {"termSofr1M": {"quoteDate": "11/17/2026", "quote": 0.04002},
               "prime": {"quoteDate": "11/17/2026", "quote": 0.0725}}
    src = PensfordSource(cache_dir=tmp_path, curve_dir=tmp_path)
    monkeypatch.setattr(src, "_fetch_live", lambda: payload)
    live = src.live_rates()
    assert live["TERM_SOFR_1M"][1] == pytest.approx(4.002)

    def boom():
        raise ConnectionError
    monkeypatch.setattr(src, "_fetch_live", boom)
    assert src.live_rates()["PRIME"][1] == pytest.approx(7.25)   # served from cache


def test_coupon_respects_floor():
    m = FloatingRateCreditModel(FloatingRateConfig(spread_pct=5.0, sofr_floor_pct=1.0))
    assert m.coupon(0.25) == pytest.approx(6.0)
    assert m.coupon(4.0) == pytest.approx(9.0)


def test_forecast_rows_and_monotonicity():
    m = FloatingRateCreditModel(FloatingRateConfig(path_months=12, ebitda_growth_pct=0.0))
    m.fit(_curve_panel([4.0 - 0.1 * i for i in range(13)]))   # falling SOFR path
    f = m.forecast(12).frame.set_index(["variable", "horizon"])["point"]
    assert f[("base_rate", 0)] == pytest.approx(4.0)
    assert f[("coupon", 12)] == pytest.approx(2.8 + 5.25)
    # Falling rates relieve borrowers; the stress is always worse than baseline.
    assert f[("share_icr_lt_1", 12)] < f[("share_icr_lt_1", 0)]
    assert f[("share_icr_lt_1_stress", 0)] > f[("share_icr_lt_1", 0)]
    assert f[("share_icr_lt_1p5", 0)] > f[("share_icr_lt_1", 0)]
    assert f[("icr_median", 0)] == pytest.approx(1.0 / (5.5 * 0.0925))


def test_higher_leverage_raises_distress_share():
    lo = FloatingRateCreditModel(FloatingRateConfig(leverage_median=4.5))
    hi = FloatingRateCreditModel(FloatingRateConfig(leverage_median=6.5))
    assert hi.share_below(1.0, 9.0) > lo.share_below(1.0, 9.0)


def test_tcred_floating_rate_block(tmp_path):
    from macrobot.forecasts.store import ForecastStore
    from macrobot.reporting.tcred import floating_rate_block, tcred_metric_rows

    store = ForecastStore(tmp_path / "f.parquet")
    assert floating_rate_block(store) is None
    m = FloatingRateCreditModel(FloatingRateConfig(path_months=12))
    m.fit(_curve_panel([4.0] * 13))
    store.append(m.forecast(12))
    block = floating_rate_block(store)
    assert block is not None and block["curve_source"] == "treasury_fwd+pensford_spot"
    assert block["path"][0]["h"] == 0 and block["path"][0]["coupon"] == pytest.approx(9.25)
    ids = {r["series_id"] for r in tcred_metric_rows(store)}
    assert {"MACRO_FLOAT_COUPON", "MACRO_FLOAT_ICR_LT1_12M_STRESS"} <= ids
