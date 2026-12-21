"""TCRED v0.2.0 export bundle: facts table + flat metrics + manifest. Offline."""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.reporting.tcred import TCRED_SCHEMA_VERSION, export_tcred_bundle


def _fc(model_id: str, rows: list[tuple[str, int, float]]) -> Forecast:
    frame = pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": float("nan"), "upper": float("nan")} for v, h, p in rows]
    )
    return Forecast(model_id=model_id, frame=frame)


@pytest.fixture()
def store(tmp_path) -> ForecastStore:
    s = ForecastStore(tmp_path / "f.parquet")
    # Two curve models with h=0 fitted curves + 12m forecasts → ensemble + forwards.
    s.append(_fc("acm_term_structure", [
        ("y_12m", 0, 4.00), ("y_120m", 0, 4.60), ("y_120m", 12, 4.70),
        ("y_12m", 12, 4.10),
    ]))
    s.append(_fc("diebold_li_dns", [
        ("y_12m", 0, 4.10), ("y_120m", 0, 4.50), ("y_120m", 12, 4.50),
        ("y_12m", 12, 3.90),
    ]))
    # Regime evidence inputs.
    s.append(_fc("excess_bond_premium", [
        ("ebp", 0, -0.3), ("recession_prob_12m", 12, 0.08),
    ]))
    return s


def test_bundle_artifacts_and_series(store: ForecastStore, tmp_path) -> None:
    paths = export_tcred_bundle(store, tmp_path / "bundle", asof=date(2026, 6, 10))
    assert paths["facts"].exists() and paths["metrics"].exists()

    flat = pd.read_csv(paths["metrics"])
    assert list(flat.columns) == ["series_id", "label", "category", "date", "value"]
    sids = set(flat["series_id"])
    # Ensemble points at h=0 and h=12 for the 10y concept + dispersion.
    assert {"MACRO_ENS_UST_10Y_0M", "MACRO_ENS_UST_10Y_0M_SD",
            "MACRO_ENS_UST_10Y_12M"} <= sids
    # Forward curve segment from the two h=0 curves (12m→120m... 12m→60m absent;
    # only segments with both maturities emit — here none of the standard
    # segments has both ends except none, so check via what IS present).
    assert (flat["date"] == "2026-06-10").all()
    # Regime evidence scalars flow through.
    assert "MACRO_REGIME_EBP_PP" in sids

    ens_10y_0m = flat.set_index("series_id").loc["MACRO_ENS_UST_10Y_0M", "value"]
    assert ens_10y_0m == pytest.approx((4.60 + 4.50) / 2)

    manifest = json.loads(paths["manifest"].read_text())
    assert manifest["tcred_schema_version"] == TCRED_SCHEMA_VERSION
    assert manifest["artifacts"]["metrics"] == "tcred_metrics.csv"
    assert {s["series_id"] for s in manifest["series"]} == sids


def test_bundle_empty_store(tmp_path) -> None:
    paths = export_tcred_bundle(ForecastStore(tmp_path / "e.parquet"),
                                tmp_path / "bundle")
    flat = pd.read_csv(paths["metrics"])
    assert flat.empty
    assert json.loads(paths["manifest"].read_text())["series"] == []

def test_views_payload(store: ForecastStore, tmp_path) -> None:
    paths = export_tcred_bundle(store, tmp_path / "b", asof=date(2026, 6, 10))
    views = json.loads(paths["views"].read_text())
    assert views["tcred_schema_version"] == TCRED_SCHEMA_VERSION
    concepts = {c["key"]: c for c in views["concepts"]}
    y10 = concepts["ust_10y"]
    h0 = next(p for p in y10["path"] if p["h_m"] == 0)
    assert h0["ensemble"] == pytest.approx((4.60 + 4.50) / 2)
    assert h0["members"]["acm_term_structure"] == pytest.approx(4.60)
    assert h0["lo"] is not None and h0["hi"] is not None
    assert views["regime"]["labels"]["credit_regime"] in (
        "risk_on", "neutral", "stressed", "unknown")
    # NaN must never leak into JSON (None instead).
    assert "NaN" not in paths["views"].read_text()


def test_single_member_concept_keeps_its_own_band(tmp_path) -> None:
    """A one-model concept (e.g. credit spreads) carries the member's band into
    the path so the dashboard can still draw an uncertainty fan."""
    s = ForecastStore(tmp_path / "f.parquet")
    frame = pd.DataFrame([
        {"variable": "hy_oas_h0", "horizon": 0, "point": 3.20, "lower": 3.20, "upper": 3.20},
        {"variable": "hy_oas_h12", "horizon": 12, "point": 3.60, "lower": 3.10, "upper": 4.10},
    ])
    s.append(Forecast(model_id="credit_spread", frame=frame))
    paths = export_tcred_bundle(s, tmp_path / "b", asof=date(2026, 6, 10))
    views = json.loads(paths["views"].read_text())
    hy = {c["key"]: c for c in views["concepts"]}["hy_oas"]
    h12 = next(p for p in hy["path"] if p["h_m"] == 12)
    assert h12["lo"] == pytest.approx(3.10)
    assert h12["hi"] == pytest.approx(4.10)
    assert h12["ensemble"] == pytest.approx(3.60)


# ── hand-off contract (situation-monitor/handoffs) ────────────────────────

def test_bundle_meets_handoff_contract(store: ForecastStore, tmp_path) -> None:
    handoffs = pytest.importorskip("handoffs")
    d = tmp_path / "bundle"
    export_tcred_bundle(store, d, asof=date(2026, 6, 10))
    assert handoffs.validate("macrobot_bundle", d) == []


def test_contract_break_raises_before_writing(store: ForecastStore, tmp_path, monkeypatch) -> None:
    handoffs = pytest.importorskip("handoffs")
    import macrobot.reporting.tcred as T

    real = T.tcred_views_payload
    monkeypatch.setattr(T, "tcred_views_payload", lambda *a, **k: {**real(*a, **k), "regime": []})
    d = tmp_path / "bundle"
    with pytest.raises(handoffs.ContractError, match="regime"):
        export_tcred_bundle(store, d, asof=date(2026, 6, 10))
    assert not (d / "tcred_manifest.json").exists()
