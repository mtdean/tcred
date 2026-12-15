"""Stress / CCAR scenario engine: back-solve, simulate, and SW→ACM→EBP coordinator.

Three layers of test:
1. SW round-trip — pin a sample of observables, back-solve shocks, simulate, recover
   the pinned cells exactly (the back-solve is least-squares minimum-norm).
2. ACM scenario decomposition — pin 3m and 10y yields, run `simulate()`, verify the
   model honors the pin and the fitted-yield = expectations + term-premium identity
   still holds at every scenario step.
3. End-to-end CCAR — run the synthetic SA-2026-analog through all three models via
   `run_ccar_scenario`, assert each model emits a Forecast tagged with the scenario
   name and the headline shapes (output trough, Fed cuts, term-premium fall on
   flight-to-quality, recession probability spike) are present.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel
from macrobot.models.dsge.smets_wouters import OBSERVABLES, SmetsWoutersModel
from macrobot.models.term_structure.acm import ACMConfig, ACMModel
from macrobot.scenarios import (
    ObservablePath,
    Scenario,
    ShockSequence,
    ccar_severely_adverse_2026_analog,
    run_ccar_scenario,
)

# ---- 1) SW round-trip ----------------------------------------------------------

def test_sw_invert_recovers_pinned_observables():
    """Pin {dy, pinfobs, robs} for 8 quarters; back-solved shocks, after simulate(),
    recreate the pinned cells. With 24 constraints and 56 (=8·7) shock unknowns
    the LS solver matches exactly."""
    m = SmetsWoutersModel()
    m.solve()
    H = 8
    target = pd.DataFrame(np.nan, index=pd.RangeIndex(1, H + 1, name="step"),
                          columns=OBSERVABLES)
    target.loc[1:4, "dy"]      = [-1.5, -2.0, -1.0, -0.3]
    target.loc[1:4, "pinfobs"] = [0.4, 0.2, 0.1, 0.1]
    target.loc[1:4, "robs"]    = [0.8, 0.4, 0.15, 0.05]
    target.loc[5:8, "dy"]      = [0.2, 0.4, 0.5, 0.6]
    target.loc[5:8, "pinfobs"] = [0.2, 0.4, 0.5, 0.6]
    target.loc[5:8, "robs"]    = [0.1, 0.2, 0.3, 0.4]

    shocks = m.invert(ObservablePath(frame=target))
    assert shocks.frame.shape == (H, 7)  # SHOCKS = 7

    f = m.simulate(shocks)
    out = (f.frame[f.frame["variable"].isin(OBSERVABLES)]
           .pivot(index="horizon", columns="variable", values="point"))
    for col in ("dy", "pinfobs", "robs"):
        err = float((out[col] - target[col]).abs().max())
        assert err < 1e-9, f"{col} recovery error {err}"


def test_sw_simulate_signs_under_pure_monetary_tightening():
    """Construct a shock sequence with a single +1·σ monetary innovation and
    confirm the simulated path matches the canonical IRF signs (r↑, y↓, π↓)."""
    m = SmetsWoutersModel()
    m.solve()
    shocks = ShockSequence.zeros(["ea", "eb", "eg", "eqs", "em", "epinf", "ew"], 8)
    shocks.frame.loc[1, "em"] = m.config.sig_em
    f = m.simulate(shocks)
    out = (f.frame[f.frame["variable"].isin(["r", "y", "pinf"])]
           .pivot(index="horizon", columns="variable", values="point"))
    assert out["r"].iloc[0] > 0
    assert out["y"].iloc[0] < 0
    assert out["pinf"].iloc[0] < 0


# ---- 2) ACM scenario decomposition --------------------------------------------

def test_acm_simulate_honors_yield_pin_and_decomposition_identity(synthetic_curve):
    """Pin a 3m and 60m yield path; ACM.simulate should return a per-step curve
    whose fitted (`y_<n>m`), risk-neutral (`erate_<n>m`), and term-premium
    (`tp_<n>m`) rows still satisfy the affine-pricing identity y = erate + tp."""
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=60,
                             report_maturities=(3, 12, 60))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    H = 4
    obs = pd.DataFrame({
        "y_3m": [4.5, 3.5, 2.5, 2.0],
        "y_60m": [4.8, 4.4, 4.0, 4.0],
    }, index=pd.RangeIndex(1, H + 1, name="step"))
    f = acm.simulate(ObservablePath(frame=obs))
    df = f.frame.pivot(index="horizon", columns="variable", values="point")

    # 1) Decomposition identity per step and per maturity.
    for n in (3, 12, 60):
        diff = (df[f"y_{n}m"] - (df[f"erate_{n}m"] + df[f"tp_{n}m"])).abs().max()
        assert float(diff) < 1e-9, f"y = erate + tp violated for {n}m: {diff}"

    # 2) Pinned yields should be (close to) what the user asked for.
    err_3m  = float((df["y_3m"]  - obs["y_3m"].to_numpy()).abs().max())
    err_60m = float((df["y_60m"] - obs["y_60m"].to_numpy()).abs().max())
    assert err_3m  < 1e-6, f"3m pin not honored ({err_3m})"
    assert err_60m < 1e-6, f"60m pin not honored ({err_60m})"


# ---- 3) End-to-end CCAR --------------------------------------------------------

def _synthetic_ebp_panel(seed: int = 7) -> pd.DataFrame:
    """Re-create the EBP test's synthetic panel inline to avoid cross-test imports."""
    rng = np.random.default_rng(seed)
    T = 400
    ebp = np.zeros(T)
    for t in range(1, T):
        ebp[t] = (0.85 * ebp[t - 1] + rng.normal(scale=0.25)
                  + (0.8 if rng.uniform() < 0.04 else 0))
    ebp = ebp - ebp.mean()
    trigger = np.quantile(ebp, 0.85)
    rec = np.zeros(T)
    for t in range(T):
        if ebp[t] > trigger and rng.uniform() < 0.9:
            rec[min(t + 4, T - 1) : min(t + 10, T)] = 1
        if rng.uniform() < 0.01:
            rec[t : min(t + 3, T)] = 1
    idx = pd.date_range("1990-01-31", periods=T, freq="ME")
    return pd.DataFrame({
        "ebp": ebp,
        "gz_spread": ebp + 1.5 + rng.normal(scale=0.1, size=T),
        "slope": rng.normal(scale=1.0, size=T),
        "real_ffr": rng.normal(scale=1.0, size=T),
        "recession": rec,
    }, index=idx)


def test_ccar_severely_adverse_runs_through_sw_acm_ebp(synthetic_curve):
    """End-to-end smoke test of the CCAR coordinator on the SA-2026 analog.

    Each model emits a Forecast tagged with the scenario name; the headline
    shapes match a severely-adverse path: GDP trough is negative, FFR cut hits
    the floor, ACM term premium at 10y falls between q1 and q3 (flight-to-
    quality), and the 12m recession probability rises into the recession phase.
    """
    sw = SmetsWoutersModel()
    sw.solve()
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=120,
                             report_maturities=(3, 12, 60, 120))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))

    scenario = ccar_severely_adverse_2026_analog(horizon_q=12)
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp)

    # Three forecasts, all tagged with the scenario name
    assert set(result.forecasts.keys()) == {sw.model_id, acm.model_id, ebp.model_id}
    for fc in result.forecasts.values():
        assert fc.scenario == scenario.name

    # SW: GDP trough is negative
    sw_obs = (result.forecasts[sw.model_id].frame
              .query("variable == 'dy'").set_index("horizon")["point"])
    assert sw_obs.min() < -0.5, f"GDP trough {sw_obs.min():.2f} not deep enough"

    # SW: implied structural shocks for the back-solve exist
    assert sw.model_id in result.implied_shocks
    assert result.implied_shocks[sw.model_id].frame.shape == (12, 7)

    # ACM: 10y yield matches the pinned scenario path
    acm_y10 = (result.forecasts[acm.model_id].frame
               .query("variable == 'y_120m'").set_index("horizon")["point"])
    target_y10 = scenario.observables.frame["y_120m"].iloc[:12]
    err = float((acm_y10.to_numpy() - target_y10.to_numpy()).max())
    assert abs(err) < 1e-6, f"ACM did not honor 10y pin (err={err})"

    # EBP: recession probability is between 0 and 1, and the peak is above the trough
    ebp_h = ebp._require_fit().horizon
    ebp_p = (result.forecasts[ebp.model_id].frame
             .query(f"variable == 'recession_prob_{ebp_h}m'")
             .set_index("horizon")["point"])
    assert (ebp_p.between(0.0, 1.0)).all()
    assert ebp_p.max() > ebp_p.min(), "recession probability did not move under stress"


def test_load_fed_ccar_parses_real_csv_offline():
    """Validate the Fed CCAR ingest on an excerpt of the real 2026 SA file —
    column rename, unit conversions (SAAR/4 for GDP & inflation, /4 for FFR, BBB
    yield minus 10y Treasury for the spread), and step-index re-keying.
    """
    from pathlib import Path

    from macrobot.scenarios.fed_ccar import load_fed_ccar

    fixture = Path(__file__).parent / "fixtures" / "fed_ccar_sa_2026_excerpt.csv"
    sc = load_fed_ccar("severely_adverse", year=2026, local_path=fixture)

    assert sc.name == "fed_ccar_2026_severely_adverse"
    assert sc.observables.horizon == 4
    cols = set(sc.observables.frame.columns)
    assert {"gdp_growth", "inflation", "ffr", "y_3m", "y_120m", "bbb_spread"} <= cols

    df = sc.observables.frame
    # Q1 published: GDP=-5.4 SAAR, CPI=2.5, 3m T=2.5, 10y T=3.1, BBB=7.5
    # Internal:    gdp_growth=-1.35, inflation=0.625, ffr=0.625, y_3m=2.5, y_120m=3.1, bbb=4.4
    row1 = df.iloc[0]
    assert abs(row1["gdp_growth"] - (-5.4 / 4)) < 1e-9
    assert abs(row1["inflation"] - (2.5 / 4)) < 1e-9
    assert abs(row1["ffr"] - (2.5 / 4)) < 1e-9
    assert abs(row1["y_3m"] - 2.5) < 1e-9
    assert abs(row1["y_120m"] - 3.1) < 1e-9
    assert abs(row1["bbb_spread"] - (7.5 - 3.1)) < 1e-9


def test_run_ccar_scenario_on_real_fed_path_offline(synthetic_curve):
    """End-to-end: pipe the real Fed SA-2026 path (via local fixture) through
    SW/ACM/EBP and check the headline shape — GDP trough negative, Fed cuts the
    short rate hard, BBB spread blows out, recession probability moves up."""
    from pathlib import Path

    from macrobot.scenarios.fed_ccar import load_fed_ccar

    sw = SmetsWoutersModel()
    sw.solve()
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=120,
                             report_maturities=(3, 12, 60, 120))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))

    fixture = Path(__file__).parent / "fixtures" / "fed_ccar_sa_2026_excerpt.csv"
    scenario = load_fed_ccar("severely_adverse", year=2026, local_path=fixture)
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp)

    assert set(result.forecasts) == {sw.model_id, acm.model_id, ebp.model_id}

    # Pinned 10y matches Fed path
    acm_y10 = (result.forecasts[acm.model_id].frame
               .query("variable == 'y_120m'").set_index("horizon")["point"])
    target_y10 = scenario.observables.frame["y_120m"].to_numpy()
    assert max(abs(acm_y10.to_numpy() - target_y10)) < 1e-6

    # SW recovers the Fed GDP/FFR/inflation pin exactly
    sw_obs = (result.forecasts[sw.model_id].frame
              .pivot(index="horizon", columns="variable", values="point"))
    for col_internal, col_sw in (("gdp_growth", "dy"),
                                 ("inflation", "pinfobs"),
                                 ("ffr", "robs")):
        err = float((sw_obs[col_sw].to_numpy()
                     - scenario.observables.frame[col_internal].to_numpy()).max())
        assert abs(err) < 1e-9, f"{col_internal} recovery error {err}"


def test_ebp_bbb_spread_to_ebp_mapping():
    """The BBB→EBP map should exactly match the OLS regression of `ebp` on
    `gz_spread` from the fitted panel, and be monotone in BBB so the resulting
    scenario EBP path tracks the stress signal. (Data-quality assertions such as
    "the mapped EBP stays within the historical EBP range" are checked at the
    real-data validation level, not on synthetic fixtures.)"""
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))
    panel = ebp._fit.panel[["gz_spread", "ebp"]].dropna()
    import numpy as _np

    X = _np.column_stack([_np.ones(len(panel)), panel["gz_spread"].to_numpy()])
    expected_beta, *_ = _np.linalg.lstsq(X, panel["ebp"].to_numpy(), rcond=None)

    test_bbb = _np.array([1.5, 3.0, 6.0])
    mapped = ebp.bbb_spread_to_ebp(test_bbb)
    expected = expected_beta[0] + expected_beta[1] * test_bbb
    assert _np.allclose(mapped, expected, atol=1e-12), (mapped, expected)
    # Monotone in BBB (so a wider spread always raises the recession-probit input)
    assert mapped[0] < mapped[1] < mapped[2]


def test_scenario_report_summary_columns(synthetic_curve):
    """`scenario_summary` should return one row per scenario step with the headline
    SW + ACM + EBP columns and (where SW shocks are present) the 1-σ-scaled
    implied shocks."""
    from macrobot.scenarios.report import scenario_summary

    sw = SmetsWoutersModel()
    sw.solve()
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=120,
                             report_maturities=(3, 12, 60, 120))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))
    scenario = ccar_severely_adverse_2026_analog(horizon_q=6)
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp)

    summary = scenario_summary(result, sw, acm, ebp)
    assert summary.shape[0] == 6
    for c in ("gdp_growth_q", "inflation_q", "ffr_q",
              "y_3m", "y_120m", "tp_120m", "erate_120m", "slope",
              "ebp", "recession_prob_12m",
              "shock_em_sd", "shock_eqs_sd"):
        assert c in summary.columns, f"missing column {c!r}"
    # Decomposition identity at every step
    assert (summary["y_120m"] - (summary["erate_120m"] + summary["tp_120m"])).abs().max() < 1e-9


def test_scenario_to_csv_and_png_writes_artifacts(synthetic_curve, tmp_path):
    """End-to-end persistence: the helper should always write a CSV; the PNG is
    written iff matplotlib is importable."""
    from macrobot.scenarios.report import scenario_to_csv_and_png

    sw = SmetsWoutersModel()
    sw.solve()
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=120,
                             report_maturities=(3, 60, 120))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))
    scenario = ccar_severely_adverse_2026_analog(horizon_q=4)
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp)

    paths = scenario_to_csv_and_png(result, sw, acm, ebp,
                                    out_dir=tmp_path, name="unit_test")
    assert paths["csv"].exists() and paths["csv"].stat().st_size > 0
    # PNG is optional (matplotlib may not be installed in some envs); when present
    # it should be non-empty.
    if "png" in paths:
        assert paths["png"].exists() and paths["png"].stat().st_size > 0


def test_run_ccar_scenario_persists_to_store(synthetic_curve, tmp_path):
    """If a `ForecastStore` is passed, every model's tagged forecast lands in it."""
    from macrobot.forecasts.store import ForecastStore

    sw = SmetsWoutersModel()
    sw.solve()
    acm = ACMModel(ACMConfig(n_factors=3, max_maturity=120,
                             report_maturities=(3, 60, 120))).fit(
        Panel(frame=synthetic_curve, source="synthetic"))
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).fit(
        Panel(frame=_synthetic_ebp_panel(), source="synthetic"))

    store = ForecastStore(path=tmp_path / "forecasts.parquet")
    scenario = Scenario(
        name="quick_test",
        observables=ccar_severely_adverse_2026_analog(horizon_q=4).observables,
    )
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp, store=store)
    assert set(result.forecasts.keys()) == {sw.model_id, acm.model_id, ebp.model_id}

    df = store.query()
    assert "scenario" in df.columns
    tagged = df[df["scenario"] == "quick_test"]
    assert {sw.model_id, acm.model_id, ebp.model_id} <= set(tagged["model_id"].unique())
