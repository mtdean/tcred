"""Synthesis layer: scenario_panel, cross_model_coherence, regime_view.

Tests populate an in-memory `ForecastStore` (via tmp_path) with hand-built SW /
ACM / EBP Forecasts that mimic the shapes the real pipeline writes, then exercise
the three view functions. No network, no model fitting — the synthesis layer is
under test in isolation, decoupled from the models.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.synthesis import (
    RegimeConfig,
    cross_model_coherence,
    regime_view,
    scenario_panel,
)

# ---- helpers to build hand-rolled forecasts ----------------------------------

def _path_forecast(
    model_id: str,
    rows: dict[str, list[float]],
    *,
    scenario: str | None = None,
    run_ts: datetime | None = None,
) -> Forecast:
    """Build a multi-step Forecast with one row per (variable, step)."""
    out_rows = []
    for var, path in rows.items():
        for step, val in enumerate(path, start=1):
            out_rows.append({
                "variable": var, "horizon": step,
                "point": val, "lower": float("nan"), "upper": float("nan"),
            })
    fc = Forecast(model_id=model_id, frame=pd.DataFrame(out_rows), vintage=None)
    fc.scenario = scenario
    if run_ts is not None:
        fc.run_ts = run_ts
    return fc


def _populate(store: ForecastStore) -> None:
    """Stand up a small but realistic store: SW + ACM + EBP for baseline + SA."""
    # Common path index 1..4 (a 4-quarter window keeps tests tight)
    # Baseline (no scenario tag)
    store.append(_path_forecast("smets_wouters_2007", {
        "dy":      [0.5,  0.5,  0.5,  0.5],   # quarterly GDP growth %, steady
        "pinfobs": [0.55, 0.55, 0.55, 0.55],  # inflation %/q (≈ 2.2% ann)
        "robs":    [0.85, 0.85, 0.80, 0.78],  # FFR %/q (≈ 3.4% ann)
    }))
    store.append(_path_forecast("acm_term_structure", {
        "y_3m":       [3.6, 3.4, 3.2, 3.1],
        "y_120m":     [4.1, 4.1, 4.1, 4.1],
        "erate_120m": [3.3, 3.3, 3.3, 3.3],
        "tp_120m":    [0.8, 0.8, 0.8, 0.8],
    }))
    store.append(_path_forecast("excess_bond_premium", {
        "ebp":                 [-0.3, -0.3, -0.2, -0.2],
        "recession_prob_12m":  [0.07, 0.07, 0.06, 0.06],
    }))

    # SA scenario (tagged)
    sa_ts = datetime(2026, 5, 29, 12, 0, 0)
    store.append(_path_forecast("smets_wouters_2007", {
        "dy":      [-1.35, -1.23, -0.95, -0.68],
        "pinfobs": [0.62,  0.45,  0.28,  0.25],
        "robs":    [0.62,  0.025, 0.025, 0.025],
    }, scenario="sa_2026", run_ts=sa_ts))
    store.append(_path_forecast("acm_term_structure", {
        "y_3m":       [2.5,  0.1,   0.1,   0.1],
        "y_120m":     [3.1,  2.7,   2.4,   2.3],
        "erate_120m": [2.88, 3.84,  3.93,  3.96],
        "tp_120m":    [0.22, -1.14, -1.53, -1.66],
    }, scenario="sa_2026", run_ts=sa_ts))
    store.append(_path_forecast("excess_bond_premium", {
        "ebp":                [1.27, 1.79, 1.88, 1.83],
        "recession_prob_12m": [0.83, 0.82, 0.89, 0.88],
    }, scenario="sa_2026", run_ts=sa_ts))


# ---- scenario_panel ---------------------------------------------------------

def test_scenario_panel_returns_side_by_side_with_delta(tmp_path):
    """With two scenarios, the panel should have one column per scenario plus a
    `delta` column (= scenarios[1] − scenarios[0]) and the headline variables
    laid out as rows under (step, variable)."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)

    panel = scenario_panel(store, scenarios=["baseline", "sa_2026"])
    assert set(panel.columns) == {"baseline", "sa_2026", "delta"}
    # Spot-check: SA's dy at step 1 is −1.35 vs baseline 0.5 → delta −1.85
    val = panel.loc[(1, "dy"), "delta"]
    assert abs(val - (-1.85)) < 1e-9, val
    # SA's 10y tp at step 4 is −1.66 vs baseline 0.8 → delta −2.46
    val = panel.loc[(4, "tp_120m"), "delta"]
    assert abs(val - (-2.46)) < 1e-9, val


def test_scenario_panel_handles_missing_variable(tmp_path):
    """Asking for a variable no model writes should leave NaN, not error."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    panel = scenario_panel(store, scenarios=["sa_2026"],
                           variables=["dy", "nonexistent_var"])
    # Only `dy` should appear in the row index; `nonexistent_var` is filtered out
    # by the pivot because no rows match it.
    assert "dy" in panel.index.get_level_values("variable")
    assert "nonexistent_var" not in panel.index.get_level_values("variable")


# ---- cross_model_coherence --------------------------------------------------

def test_cross_model_coherence_flags_short_rate_gap(tmp_path):
    """Construct a baseline where SW's terminal annualized FFR diverges sharply
    from ACM's 10y avg-short-rate component; the short_rate_level check should
    label it `gap`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    # SW says ~3.4% annualized FFR; ACM says E[r] = 7.0% — clearly inconsistent.
    store.append(_path_forecast("smets_wouters_2007", {
        "dy":      [0.5,  0.5,  0.5,  0.5],
        "pinfobs": [0.55, 0.55, 0.55, 0.55],
        "robs":    [0.85, 0.85, 0.85, 0.85],   # → 3.4% annualized
    }))
    store.append(_path_forecast("acm_term_structure", {
        "y_3m":       [3.5, 3.5, 3.5, 3.5],
        "y_120m":     [7.0, 7.0, 7.0, 7.0],
        "erate_120m": [7.0, 7.0, 7.0, 7.0],    # diverges from SW
        "tp_120m":    [0.0, 0.0, 0.0, 0.0],
    }))
    store.append(_path_forecast("excess_bond_premium", {
        "ebp":                 [-0.3] * 4,
        "recession_prob_12m":  [0.07] * 4,
    }))

    checks = cross_model_coherence(store)
    short = checks.set_index("name").loc["short_rate_level"]
    assert short["label"] == "gap"
    assert abs(short["value_a"] - 3.40) < 0.01
    assert abs(short["value_b"] - 7.00) < 0.01


def test_cross_model_coherence_passes_when_models_agree(tmp_path):
    """The baseline `_populate` data has SW FFR ≈ 3.1% annualized, ACM E[r] = 3.3% —
    well within the default 1.5pp tolerance."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    checks = cross_model_coherence(store, scenario=None)
    short = checks.set_index("name").loc["short_rate_level"]
    assert short["label"] == "ok"


def test_cross_model_coherence_flags_stress_sign_disagreement(tmp_path):
    """SW says GDP growing fine, EBP says P(rec) = 0.9 — that's a real disagreement
    in the stress-sign check."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    store.append(_path_forecast("smets_wouters_2007", {
        "dy": [0.5, 0.5, 0.5, 0.5],
        "pinfobs": [0.55, 0.55, 0.55, 0.55],
        "robs": [0.85] * 4,
    }))
    store.append(_path_forecast("acm_term_structure", {
        "y_3m": [3.4] * 4, "y_120m": [4.0] * 4,
        "erate_120m": [3.4] * 4, "tp_120m": [0.6] * 4,
    }))
    store.append(_path_forecast("excess_bond_premium", {
        "ebp": [2.0] * 4,
        "recession_prob_12m": [0.9] * 4,
    }))
    checks = cross_model_coherence(store)
    stress = checks.set_index("name").loc["stress_sign"]
    assert stress["label"] == "gap"


# ---- regime_view ------------------------------------------------------------

def test_regime_view_labels_benign_baseline_correctly(tmp_path):
    """The `_populate` baseline should give risk-on credit, neutral/tight rates
    (real FFR = (0.78 − 0.55)·4 = 0.92), low recession risk, non-inverted curve."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    rv = regime_view(store, scenario=None)
    assert rv.credit_regime == "risk_on"          # ebp = −0.2 < 0
    assert rv.recession_risk == "low"             # P(rec) ≈ 0.06
    assert not rv.curve_inverted                  # y_120m > y_3m
    # Real FFR ~ 0.92% → in the "neutral" bucket (0 < 0.92 < 1.5)
    assert rv.rate_regime == "neutral"
    assert abs(rv.evidence["ebp_pp"] - (-0.2)) < 1e-9


def test_regime_view_labels_severely_adverse_correctly(tmp_path):
    """The SA scenario should flip credit to stressed, recession to high, rates
    to easy (real FFR ≈ (0.025 − 0.25)·4 = −0.9%), with a still-positive slope."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    rv = regime_view(store, scenario="sa_2026")
    assert rv.credit_regime == "stressed"         # ebp = 1.83 > 1.0
    assert rv.recession_risk == "high"            # P(rec) ≈ 0.88
    assert rv.rate_regime == "easy"               # real FFR ≈ −0.9%
    assert not rv.curve_inverted                  # 2.3 > 0.1


def test_regime_view_respects_overridden_config(tmp_path):
    """A stricter `credit_ebp_stressed_above` should pull a borderline regime up."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # On SA the EBP is 1.83. With default 1.0 threshold → stressed. Tighten to 2.5 → neutral.
    cfg = RegimeConfig(credit_ebp_stressed_above=2.5)
    rv = regime_view(store, scenario="sa_2026", config=cfg)
    assert rv.credit_regime == "neutral"


def test_regime_view_returns_unknown_when_store_empty(tmp_path):
    """An empty store should not crash — every label should be `unknown`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    rv = regime_view(store, scenario=None)
    assert rv.credit_regime == "unknown"
    assert rv.rate_regime == "unknown"
    assert rv.recession_risk == "unknown"
    assert rv.recession_risk_source == "unknown"


# ---- new wiring: DNS-vs-ACM coherence check ----------------------------------

def test_cross_model_coherence_dns_agrees_with_acm_within_tolerance(tmp_path):
    """When DNS and ACM both write a fitted 10y for the same scenario and the
    yields agree within the default 25-bp tolerance, the check passes `ok`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # DNS fitted 10y at 4.10% — same as ACM in `_populate`
    store.append(_path_forecast("diebold_li_dns", {
        "y_120m": [4.10, 4.10, 4.10, 4.10],
    }))
    checks = cross_model_coherence(store, scenario=None)
    dns_check = checks.set_index("name").loc["dns_vs_acm_curve_agreement"]
    assert dns_check["label"] == "ok"
    assert abs(dns_check["gap"]) < 1e-9          # exact agreement in this fixture


def test_cross_model_coherence_dns_flags_gap_above_tolerance(tmp_path):
    """A 50-bp DNS-vs-ACM disagreement above the default 25-bp tolerance is `gap`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    store.append(_path_forecast("diebold_li_dns", {
        "y_120m": [4.60, 4.60, 4.60, 4.60],      # 50bp above ACM's 4.10
    }))
    checks = cross_model_coherence(store, scenario=None)
    dns_check = checks.set_index("name").loc["dns_vs_acm_curve_agreement"]
    assert dns_check["label"] == "gap"
    assert abs(dns_check["gap"] - 50.0) < 1e-9   # 50bp gap reported in bp


def test_cross_model_coherence_dns_missing_when_dns_not_in_store(tmp_path):
    """If DNS hasn't been run for this scenario the check is `missing`, not `gap`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)                              # populates ACM but not DNS
    checks = cross_model_coherence(store, scenario=None)
    dns_check = checks.set_index("name").loc["dns_vs_acm_curve_agreement"]
    assert dns_check["label"] == "missing"


# ---- new wiring: regime_view uses ensemble when available -------------------

def test_regime_view_prefers_ensemble_probability_when_available(tmp_path):
    """When the `recession_ensemble` model is in the store, `regime_view` should
    use the ensemble's `recession_prob_12m_ensemble` (and tag the source as
    `"ensemble"`), expose the per-component agreement SD in `evidence`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)                              # adds EBP with P(rec)=0.06
    # Add the ensemble with a much higher probability — should win over EBP
    store.append(_path_forecast("recession_ensemble", {
        "recession_prob_12m_ensemble": [0.65, 0.65, 0.65, 0.65],
        "component_disagreement_sd":   [0.08, 0.08, 0.08, 0.08],
        "recession_prob_12m_sahm":     [0.55, 0.55, 0.55, 0.55],
        "recession_prob_12m_yield_curve": [0.70, 0.70, 0.70, 0.70],
        "recession_prob_12m_ebp":      [0.70, 0.70, 0.70, 0.70],
    }))
    rv = regime_view(store, scenario=None)
    assert rv.recession_risk_source == "ensemble"
    # Ensemble probability 0.65 > 0.50 default `rec_high_above` → "high"
    assert rv.recession_risk == "high"
    assert abs(rv.evidence["p_recession_12m"] - 0.65) < 1e-9
    # Disagreement SD + per-component probabilities surfaced as evidence
    assert abs(rv.evidence["ensemble_disagreement_sd"] - 0.08) < 1e-9
    for c in ("sahm", "yield_curve", "ebp"):
        assert f"p_rec_{c}" in rv.evidence


def test_regime_view_falls_back_to_ebp_when_ensemble_absent(tmp_path):
    """Without an ensemble run, `regime_view` should fall back to EBP's
    recession_prob_12m as it did originally."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)                              # EBP only, no ensemble
    rv = regime_view(store, scenario=None)
    assert rv.recession_risk_source == "ebp_only"
    # EBP P(rec) ≈ 0.06 → "low"
    assert rv.recession_risk == "low"
    assert abs(rv.evidence["p_recession_12m"] - 0.06) < 1e-9


def test_cross_model_coherence_ap_agrees_with_acm_expected_rate(tmp_path):
    """When AP and ACM both write a 10y expected-short-rate and the values
    agree within the default 1.5pp tolerance, the check passes `ok`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # ACM `erate_120m` in _populate is 3.3; give AP a near-identical 3.4
    store.append(_path_forecast("ang_piazzesi_macro_finance", {
        "y_120m":     [4.1, 4.1, 4.1, 4.1],
        "erate_120m": [3.4, 3.4, 3.4, 3.4],
        "tp_120m":    [0.7, 0.7, 0.7, 0.7],
    }))
    checks = cross_model_coherence(store, scenario=None)
    ap_check = checks.set_index("name").loc["ap_vs_acm_expected_rate"]
    assert ap_check["label"] == "ok"
    assert abs(ap_check["gap"] - 0.1) < 1e-9


def test_cross_model_coherence_ap_flags_gap_when_macro_anchoring_diverges(tmp_path):
    """A 2.5pp gap between AP's macro-anchored expected rate and ACM's
    pure-latent expected rate is above the 1.5pp default → `gap`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # ACM `erate_120m` = 3.3; AP says 5.8 → macro anchoring pulling expectations
    # 2.5pp higher (e.g. inflation factor elevated)
    store.append(_path_forecast("ang_piazzesi_macro_finance", {
        "erate_120m": [5.8, 5.8, 5.8, 5.8],
        "tp_120m":    [-1.7, -1.7, -1.7, -1.7],
    }))
    checks = cross_model_coherence(store, scenario=None)
    ap_check = checks.set_index("name").loc["ap_vs_acm_expected_rate"]
    assert ap_check["label"] == "gap"
    assert abs(ap_check["gap"] - 2.5) < 1e-9


def test_cross_model_coherence_ap_missing_when_ap_not_in_store(tmp_path):
    """When AP hasn't been run for this scenario, the check is `missing`."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)                              # populates ACM but not AP
    checks = cross_model_coherence(store, scenario=None)
    ap_check = checks.set_index("name").loc["ap_vs_acm_expected_rate"]
    assert ap_check["label"] == "missing"


def test_regime_view_surfaces_wu_xia_shadow_signals(tmp_path):
    """When Wu-Xia is in the store, `regime_view` should surface `shadow_rate`
    + `shadow_vs_ffr_gap` in evidence and map `stance_ord` back to the
    `shadow_stance` string field."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # Wu-Xia: shadow = -2.0 (ELB-binding), ffr_actual = 0.1, gap = -2.1, stance_ord=0
    store.append(_path_forecast("wu_xia_shadow_rate", {
        "shadow_rate":       [-2.0, -2.0, -2.0, -2.0],
        "ffr_actual":        [0.1,  0.1,  0.1,  0.1],
        "shadow_vs_ffr_gap": [-2.1, -2.1, -2.1, -2.1],
        "stance_ord":        [0.0,  0.0,  0.0,  0.0],     # accommodative_zlb
    }))
    rv = regime_view(store, scenario=None)
    assert rv.shadow_stance == "accommodative_zlb"
    assert abs(rv.evidence["shadow_rate"] - (-2.0)) < 1e-9
    assert abs(rv.evidence["shadow_vs_ffr_gap"] - (-2.1)) < 1e-9


def test_regime_view_shadow_stance_unknown_when_wu_xia_absent(tmp_path):
    """Without a Wu-Xia run, `shadow_stance` defaults to `unknown` and the
    shadow-rate evidence fields are absent."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)                              # no Wu-Xia
    rv = regime_view(store, scenario=None)
    assert rv.shadow_stance == "unknown"
    assert "shadow_rate" not in rv.evidence
    assert "shadow_vs_ffr_gap" not in rv.evidence


def test_regime_view_surfaces_ap_macro_anchored_decomposition(tmp_path):
    """When AP is in the store, `regime_view.evidence` should carry its
    macro-anchored 10y expected-rate and term-premium components."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    store.append(_path_forecast("ang_piazzesi_macro_finance", {
        "erate_120m": [3.5, 3.5, 3.5, 3.5],
        "tp_120m":    [0.6, 0.6, 0.6, 0.6],
    }))
    rv = regime_view(store, scenario=None)
    assert abs(rv.evidence["ap_erate_120m_pct"] - 3.5) < 1e-9
    assert abs(rv.evidence["ap_tp_120m_pct"] - 0.6) < 1e-9


def test_regime_view_recession_risk_source_unknown_when_neither_available(tmp_path):
    """When neither ensemble nor EBP recession probabilities are in the store
    (e.g. only SW/ACM ran), recession_risk is `unknown` and source records it."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    # SW + ACM only — no EBP, no ensemble
    store.append(_path_forecast("smets_wouters_2007", {
        "dy": [0.5] * 4, "pinfobs": [0.55] * 4, "robs": [0.85] * 4,
    }))
    store.append(_path_forecast("acm_term_structure", {
        "y_3m": [3.6] * 4, "y_120m": [4.1] * 4,
        "erate_120m": [3.3] * 4, "tp_120m": [0.8] * 4,
    }))
    rv = regime_view(store, scenario=None)
    assert rv.recession_risk == "unknown"
    assert rv.recession_risk_source == "unknown"


def test_scenario_panel_uses_latest_run(tmp_path):
    """If the same (model, scenario) is written twice, only the latest run shows up."""
    store = ForecastStore(path=tmp_path / "f.parquet")
    _populate(store)
    # Write a STALE SA run for SW (earlier timestamp) — must not overwrite the fresh one
    stale_ts = datetime(2026, 5, 29, 11, 0, 0)   # earlier than the 12:00 sa_ts
    store.append(_path_forecast("smets_wouters_2007", {
        "dy":      [10.0, 10.0, 10.0, 10.0],
        "pinfobs": [0.0,  0.0,  0.0,  0.0],
        "robs":    [0.0,  0.0,  0.0,  0.0],
    }, scenario="sa_2026", run_ts=stale_ts))

    panel = scenario_panel(store, scenarios=["sa_2026"])
    # The fresh path (dy = -1.35 at step 1) should win, not the stale 10.0
    val = panel.loc[(1, "dy"), "sa_2026"]
    assert abs(val - (-1.35)) < 1e-9, val


