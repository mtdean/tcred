"""Cross-model forecast ensemble view (`synthesis/ensemble.py`) + registry coverage.

Tests populate a `ForecastStore` under tmp_path with hand-built forecasts that
mimic the shapes (and units) the real models write, then check that
`forecast_ensemble` aligns horizons across frequencies, normalizes units, and
emits correct ensemble mean / dispersion rows. No network, no model fitting.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from macrobot.forecasts.registry import REGISTRY, register_defaults
from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis import ENSEMBLE_ID, forecast_ensemble, forward_curve


def _fc(
    model_id: str,
    rows: list[tuple[str, int, float]],
    *,
    scenario: str | None = None,
    run_ts: datetime | None = None,
) -> Forecast:
    frame = pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": float("nan"), "upper": float("nan")} for v, h, p in rows]
    )
    fc = Forecast(model_id=model_id, frame=frame, vintage=None, scenario=scenario)
    if run_ts is not None:
        fc.run_ts = run_ts
    return fc


@pytest.fixture()
def store(tmp_path) -> ForecastStore:
    s = ForecastStore(tmp_path / "forecasts.parquet")
    # Three curve models agree-ish on the fitted 10y at a 12-month horizon.
    s.append(_fc("acm_term_structure", [("y_120m", 12, 4.10)]))
    s.append(_fc("diebold_li_dns", [("y_120m", 12, 4.16)]))
    s.append(_fc("ang_piazzesi_macro_finance", [("y_120m", 12, 4.30)]))
    # GDP growth: SW in %/q at quarterly steps; BVAR + DFM in decimal Δlog.
    s.append(_fc("smets_wouters_2007", [("dy", 1, 0.50), ("dy", 2, 0.45)]))
    s.append(_fc("bvar_minnesota", [("GDPC1", 1, 0.0050), ("GDPC1", 2, 0.0048)]))
    s.append(_fc("stock_watson_dfm", [("GDPC1_now", 0, 0.0060), ("GDPC1_h1", 1, 0.0040)]))
    # Single-member concept: unemployment level from the Sahm panel.
    s.append(_fc("sahm_rule", [("unrate", 0, 4.4)]))
    return s


def test_yield_concept_members_and_ensemble(store: ForecastStore) -> None:
    out = forecast_ensemble(store)
    y10 = out[(out["concept"] == "ust_10y") & (out["horizon_m"] == 12)]
    members = y10[y10["kind"] == "member"]
    assert set(members["model_id"]) == {
        "acm_term_structure", "diebold_li_dns", "ang_piazzesi_macro_finance",
    }
    ens = y10[y10["kind"] == "ensemble"]
    assert len(ens) == 1
    row = ens.iloc[0]
    pts = np.array([4.10, 4.16, 4.30])
    assert row["model_id"] == ENSEMBLE_ID
    assert row["point"] == pytest.approx(pts.mean())
    assert row["dispersion_sd"] == pytest.approx(pts.std(ddof=0))
    assert row["lower"] == pytest.approx(pts.mean() - pts.std(ddof=0))
    assert row["upper"] == pytest.approx(pts.mean() + pts.std(ddof=0))
    assert int(row["n_models"]) == 3


def test_gdp_units_and_horizon_alignment(store: ForecastStore) -> None:
    """Quarterly steps land on months 3, 6, …; Δlog members are scaled ×100."""
    out = forecast_ensemble(store)
    gdp = out[out["concept"] == "gdp_growth"]
    q1 = gdp[(gdp["horizon_m"] == 3) & (gdp["kind"] == "member")]
    by_model = q1.set_index("model_id")["point"]
    assert by_model["smets_wouters_2007"] == pytest.approx(0.50)
    assert by_model["bvar_minnesota"] == pytest.approx(0.50)      # 0.0050 ×100
    assert by_model["stock_watson_dfm"] == pytest.approx(0.40)    # 0.0040 ×100
    ens_q1 = gdp[(gdp["horizon_m"] == 3) & (gdp["kind"] == "ensemble")].iloc[0]
    assert ens_q1["point"] == pytest.approx(np.mean([0.50, 0.50, 0.40]))
    assert int(ens_q1["n_models"]) == 3
    # DFM nowcast sits alone at horizon 0 (no ensemble row with min_members=2).
    now = gdp[gdp["horizon_m"] == 0]
    assert set(now["kind"]) == {"member"}
    assert now.iloc[0]["point"] == pytest.approx(0.60)


def test_single_member_concept_has_no_ensemble_row(store: ForecastStore) -> None:
    out = forecast_ensemble(store)
    unemp = out[out["concept"] == "unemployment"]
    assert len(unemp) == 1
    assert unemp.iloc[0]["kind"] == "member"
    assert unemp.iloc[0]["point"] == pytest.approx(4.4)


def test_scenario_rows_excluded_from_baseline(store: ForecastStore) -> None:
    store.append(_fc("acm_term_structure", [("y_120m", 12, 2.00)],
                     scenario="sa_2026", run_ts=datetime(2026, 6, 1)))
    out = forecast_ensemble(store)  # baseline view
    acm = out[(out["concept"] == "ust_10y") & (out["model_id"] == "acm_term_structure")]
    assert acm.iloc[0]["point"] == pytest.approx(4.10)
    sa = forecast_ensemble(store, scenario="sa_2026")
    assert set(sa["model_id"]) == {"acm_term_structure"}
    assert sa.iloc[0]["point"] == pytest.approx(2.00)


def test_latest_run_wins(store: ForecastStore) -> None:
    store.append(_fc("acm_term_structure", [("y_120m", 12, 4.50)],
                     run_ts=datetime(2027, 1, 1)))
    out = forecast_ensemble(store)
    acm = out[(out["concept"] == "ust_10y") & (out["model_id"] == "acm_term_structure")]
    assert len(acm) == 1
    assert acm.iloc[0]["point"] == pytest.approx(4.50)


def test_empty_store_returns_empty_frame(tmp_path) -> None:
    out = forecast_ensemble(ForecastStore(tmp_path / "empty.parquet"))
    assert out.empty
    assert "concept" in out.columns and "dispersion_sd" in out.columns


# ---- implied forward curve -----------------------------------------------------


def test_forward_curve_math_and_ensemble(tmp_path) -> None:
    s = ForecastStore(tmp_path / "f.parquet")
    # h=0 fitted curves; h=12 rows must be ignored by forward_curve.
    s.append(_fc("acm_term_structure", [
        ("y_12m", 0, 4.00), ("y_60m", 0, 4.50), ("y_120m", 0, 4.70),
        ("y_12m", 12, 9.99),
    ]))
    s.append(_fc("diebold_li_dns", [
        ("y_3m", 0, 3.80), ("y_12m", 0, 4.10), ("y_60m", 0, 4.40),
    ]))
    out = forward_curve(s)

    # ACM 12m→60m: (60·4.5 − 12·4.0)/48 = 4.625 — exact.
    acm = out[(out["model_id"] == "acm_term_structure")].set_index("segment")
    assert acm.loc["12m→60m", "point"] == pytest.approx((60 * 4.50 - 12 * 4.00) / 48)
    # ACM has no y_3m → no 3m→12m row for it; DNS has no y_120m → no 60m→120m.
    assert "3m→12m" not in acm.index
    dns = out[(out["model_id"] == "diebold_li_dns")].set_index("segment")
    assert dns.loc["3m→12m", "point"] == pytest.approx((12 * 4.10 - 3 * 3.80) / 9)
    assert "60m→120m" not in dns.index

    # Ensemble only where ≥2 models share the segment (12m→60m).
    ens = out[out["kind"] == "ensemble"].set_index("segment")
    assert list(ens.index) == ["12m→60m"]
    dns_fwd = (60 * 4.40 - 12 * 4.10) / 48
    acm_fwd = (60 * 4.50 - 12 * 4.00) / 48
    mean = (acm_fwd + dns_fwd) / 2
    sd = abs(acm_fwd - dns_fwd) / 2
    row = ens.loc["12m→60m"]
    assert row["point"] == pytest.approx(mean)
    assert row["lower"] == pytest.approx(mean - sd)
    assert int(row["n_models"]) == 2


def test_forward_curve_empty_store(tmp_path) -> None:
    out = forward_curve(ForecastStore(tmp_path / "e.parquet"))
    assert out.empty and "segment" in out.columns


# ---- registry coverage ---------------------------------------------------------


def test_register_defaults_covers_live_models() -> None:
    register_defaults()
    ids = set(REGISTRY.all())
    expected = {
        "acm_term_structure", "diebold_li_dns", "ang_piazzesi_macro_finance",
        "tips_breakeven_decomposition", "wu_xia_shadow_rate",
        "excess_bond_premium", "sahm_rule", "yield_curve_recession_probit",
        "nfci", "recession_ensemble", "stock_watson_dfm", "bvar_minnesota",
        "smets_wouters_2007",
    }
    assert expected <= ids


def test_recession_ensemble_has_live_builder() -> None:
    from macrobot.models.credit.recession_ensemble import RecessionEnsembleModel

    assert hasattr(RecessionEnsembleModel, "from_fred")
