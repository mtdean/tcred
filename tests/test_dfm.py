"""Static-PCA Dynamic Factor Model: factor recovery + bridge regression on
synthetic data, plus shape / nowcast / forecast contracts."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.nowcasting.dfm import DFMConfig, DynamicFactorModel


def _synthetic_panel(seed: int = 11, T: int = 200, N: int = 10,
                     K_true: int = 2) -> pd.DataFrame:
    """A standardized macro-style panel driven by K_true persistent factors plus
    idiosyncratic noise. Includes a `target` column that loads on both factors so
    the bridge equation has real signal to recover."""
    rng = np.random.default_rng(seed)
    # Persistent VAR(1) factors
    F = np.zeros((T, K_true))
    A = np.diag([0.85, 0.70])[:K_true, :K_true]
    for t in range(1, T):
        F[t] = A @ F[t - 1] + rng.normal(scale=[0.5, 0.6][:K_true], size=K_true)
    # Loadings (each series loads on both factors with some idiosyncratic mix)
    L = rng.normal(scale=1.0, size=(N, K_true))
    noise = rng.normal(scale=0.3, size=(T, N))
    X = F @ L.T + noise                                       # T × N

    cols = [f"x{i+1}" for i in range(N)]
    df = pd.DataFrame(X, index=pd.date_range("1990-03-31", periods=T, freq="QE"),
                      columns=cols)
    # The bridge target: GDPC1-like — strong load on factor 1, weaker on factor 2.
    df["GDPC1"] = 0.7 * F[:, 0] + 0.3 * F[:, 1] + rng.normal(scale=0.2, size=T)
    return df


def test_dfm_fits_and_recovers_factors():
    """On a balanced standardized synthetic panel, the first two PCA factors
    should explain a majority of the variance and the bridge R² should be
    comfortably above the configured target."""
    df = _synthetic_panel()
    # Override the panel to use the synthetic series (no FRED, no tcodes — the
    # synthetic data is already standardized-ish). The model still does its own
    # mean/std normalization.
    panel = {c: 1 for c in df.columns if c != "GDPC1"}   # tcode=1 = level
    panel["GDPC1"] = 1
    cfg = DFMConfig(n_factors=2, panel=panel, target_series="GDPC1",
                    bridge_r2_target=0.40, factor_var_share_target=0.40,
                    min_obs_per_series=20)
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))

    f = m._fit
    assert f is not None
    # The first 2 factors should explain > 40% of variance on this DGP.
    assert f.factor_var_share > 0.40, f"factor var share too low: {f.factor_var_share}"
    # Bridge R² should be high on synthetic data where target loads cleanly on factors.
    assert f.bridge_r2 > 0.40, f"bridge R² too low: {f.bridge_r2}"
    # Reproduce should pass at the default thresholds.
    assert m.reproduce().passed


def test_dfm_forecast_shape_and_bands():
    """Forecast emits one `target_now` row + H `target_h{i}` rows + diagnostics."""
    df = _synthetic_panel()
    panel = {c: 1 for c in df.columns}
    cfg = DFMConfig(n_factors=2, panel=panel, target_series="GDPC1",
                    min_obs_per_series=20)
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast(horizon=4)
    vars_ = set(fc.frame["variable"])
    assert "GDPC1_now" in vars_
    assert {f"GDPC1_h{h}" for h in range(1, 5)} <= vars_
    assert "factor_var_share" in vars_ and "bridge_r2" in vars_
    # Forecast rows have finite confidence bands
    fwd = fc.frame[fc.frame["variable"].str.startswith("GDPC1_h")]
    assert fwd["lower"].notna().all() and fwd["upper"].notna().all()
    assert (fwd["lower"] < fwd["point"]).all() and (fwd["point"] < fwd["upper"]).all()


def test_dfm_nowcast_matches_last_in_sample_fit():
    """`nowcast()` is exactly the bridge equation evaluated at the most recent
    factor state — i.e., the last fitted value of the target."""
    df = _synthetic_panel()
    panel = {c: 1 for c in df.columns}
    cfg = DFMConfig(n_factors=2, panel=panel, target_series="GDPC1",
                    min_obs_per_series=20)
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))
    f = m._fit
    # Recompute the last fitted value by hand to verify
    last_F = f.factors.to_numpy()[-1]
    expected = float(f.bridge_beta[0] + f.bridge_beta[1:] @ last_F)
    assert abs(m.nowcast() - expected) < 1e-12


def test_dfm_factor_loadings_shape_and_labels():
    df = _synthetic_panel(N=8)
    panel = {c: 1 for c in df.columns}
    cfg = DFMConfig(n_factors=3, panel=panel, target_series="GDPC1",
                    min_obs_per_series=20)
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))
    L = m.factor_loadings()
    assert L.shape == (len(m._fit.series_names), 3)
    assert list(L.columns) == ["F1", "F2", "F3"]
    # Rows = post-cleaning series, including the target
    assert set(L.index) == set(m._fit.series_names)


def test_dfm_drops_sparse_columns():
    """A column with mostly NaN should be dropped before PCA, not error out."""
    df = _synthetic_panel(N=6)
    df["sparse"] = np.nan
    df.iloc[:10, df.columns.get_loc("sparse")] = 1.0           # only 10 non-NaN
    panel = {c: 1 for c in df.columns}
    cfg = DFMConfig(n_factors=2, panel=panel, target_series="GDPC1",
                    min_obs_per_series=20)                     # 20 is the cutoff
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))
    assert "sparse" not in m._fit.series_names


def test_dfm_var_transition_is_stable_on_synthetic():
    """The VAR(1) we fit on the factor scores should have spectral radius < 1
    (the underlying DGP is stable, so the estimated factor dynamics should be too)."""
    df = _synthetic_panel(T=300)
    panel = {c: 1 for c in df.columns}
    cfg = DFMConfig(n_factors=2, panel=panel, target_series="GDPC1",
                    min_obs_per_series=20)
    m = DynamicFactorModel(cfg).fit(Panel(frame=df, source="synthetic"))
    eig = np.linalg.eigvals(m._fit.var_A)
    assert np.max(np.abs(eig)) < 1.0, f"VAR not stable: max |eig| = {np.max(np.abs(eig))}"
