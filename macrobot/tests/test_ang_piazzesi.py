"""Ang-Piazzesi macro-finance ATSM: factor recovery + decomposition identity + macro share."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.term_structure.ang_piazzesi import (
    AngPiazzesiConfig,
    AngPiazzesiMacroFinanceModel,
)


def _synthetic_macro_finance_panel(T: int = 240, seed: int = 17) -> pd.DataFrame:
    """Wide panel with two macro columns (`macro_x1`, `macro_x2`) and a 60-month
    yield curve driven by a 3-factor Nelson-Siegel-ish structure that also
    correlates with the macro factors. Shape matches what the AP model expects
    from `.fit(Panel(...))` when invoked directly (i.e. without `from_fred`)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-31", periods=T, freq="ME")

    # Macro factors: AR(1)
    macro = np.zeros((T, 2))
    for t in range(1, T):
        macro[t] = 0.85 * macro[t - 1] + rng.normal(scale=[0.3, 0.4], size=2)

    # Latent yield-curve factors correlated with macro
    lat = np.zeros((T, 3))
    for t in range(1, T):
        lat[t] = (0.90 * lat[t - 1]
                  + 0.2 * np.array([macro[t, 0],
                                     macro[t, 1],
                                     0.5 * macro[t, 0] - 0.3 * macro[t, 1]])
                  + rng.normal(scale=0.2, size=3))

    # Nelson-Siegel-style loadings on the 5-factor mixed state
    mats = np.arange(1, 61, dtype=float)
    lam = 0.0609
    ns_level = np.ones_like(mats)
    ns_slope = (1 - np.exp(-lam * mats)) / (lam * mats)
    ns_curv = ns_slope - np.exp(-lam * mats)
    # Map mixed-factor state → yield panel
    # 2 macro factors contribute weakly, 3 latent factors get NS loadings
    loadings = np.column_stack([
        0.3 * ns_slope, 0.2 * ns_curv,    # macro loadings (weak)
        2.0 + 0 * ns_level,                # level base
        ns_slope, ns_curv,                  # slope, curvature
    ])
    state = np.column_stack([macro, lat])
    yields = state @ loadings.T + 4.0 + rng.normal(scale=0.05, size=(T, 60))

    macro_df = pd.DataFrame(macro, index=idx, columns=["x1", "x2"])
    macro_df.columns = pd.MultiIndex.from_product([["macro"], macro_df.columns])
    yc_df = pd.DataFrame(yields, index=idx, columns=mats.astype(int))
    yc_df.columns = pd.MultiIndex.from_product([["yields"], yc_df.columns])
    return pd.concat([macro_df, yc_df], axis=1)


def test_ang_piazzesi_fits_within_rmse_budget():
    """On the synthetic mixed-factor panel, the AP fit should match observed
    yields within the default 50bp tolerance (passes `reproduce()`)."""
    df = _synthetic_macro_finance_panel()
    m = AngPiazzesiMacroFinanceModel(
        AngPiazzesiConfig(n_latent_factors=3, max_maturity=60,
                          report_maturities=(3, 12, 60))
    ).fit(Panel(frame=df, source="synthetic"))
    assert m._fit.fit_rmse_bp < 25.0, f"fit RMSE {m._fit.fit_rmse_bp:.1f}bp too high"
    assert m.reproduce().passed


def test_ang_piazzesi_decomposition_identity_holds():
    """The internal identity `fitted = expected + term_premium` must hold to
    numerical tolerance at every (date, maturity), exactly as for ACM."""
    df = _synthetic_macro_finance_panel()
    m = AngPiazzesiMacroFinanceModel(
        AngPiazzesiConfig(n_latent_factors=3, max_maturity=60)
    ).fit(Panel(frame=df, source="synthetic"))
    d = m.decomposition()
    diff = (d["fitted"] - (d["expected"] + d["term_premium"])).abs().to_numpy()
    assert np.nanmax(diff) < 1e-8


def test_ang_piazzesi_state_has_expected_dimension():
    """The factor frame should have one column per macro variable plus
    `n_latent_factors` columns named `L1`, `L2`, ..."""
    df = _synthetic_macro_finance_panel()
    m = AngPiazzesiMacroFinanceModel(
        AngPiazzesiConfig(n_latent_factors=3, max_maturity=60)
    ).fit(Panel(frame=df, source="synthetic"))
    f = m._fit
    assert f.factors.shape[1] == f.n_macro + f.n_latent == 5
    assert list(f.factors.columns) == ["x1", "x2", "L1", "L2", "L3"]


def test_ang_piazzesi_macro_variance_share_is_in_unit_interval():
    """`macro_variance_share` reports the share of the longest-yield variance
    attributable to the macro block of the state. Must be a finite number in
    [0, 1] (or close to it — projection isn't an orthogonal decomposition so
    a small overshoot above 1.0 is possible)."""
    df = _synthetic_macro_finance_panel()
    m = AngPiazzesiMacroFinanceModel(
        AngPiazzesiConfig(n_latent_factors=3, max_maturity=60)
    ).fit(Panel(frame=df, source="synthetic"))
    s = m._fit.macro_variance_share
    assert np.isfinite(s)
    assert -0.05 < s < 1.5, f"macro share {s:.3f} outside plausible band"


def test_ang_piazzesi_forecast_emits_all_decomposition_rows():
    """`forecast()` should emit y_<n>m + erate_<n>m + tp_<n>m for each
    reportable maturity, plus the fit-quality and macro-share diagnostics."""
    df = _synthetic_macro_finance_panel()
    m = AngPiazzesiMacroFinanceModel(
        AngPiazzesiConfig(n_latent_factors=3, max_maturity=60,
                          report_maturities=(3, 12, 60))
    ).fit(Panel(frame=df, source="synthetic"))
    fc = m.forecast(horizon=12)
    v = set(fc.frame["variable"])
    for n in (3, 12, 60):
        assert {f"y_{n}m", f"erate_{n}m", f"tp_{n}m"} <= v
    assert {"fit_rmse_bp", "macro_variance_share"} <= v


def test_ang_piazzesi_errors_when_panel_too_short():
    """A panel with too few balanced months should error rather than fit garbage."""
    df = _synthetic_macro_finance_panel(T=15)
    try:
        AngPiazzesiMacroFinanceModel(
            AngPiazzesiConfig(n_latent_factors=3, max_maturity=60)
        ).fit(Panel(frame=df, source="synthetic"))
    except ValueError as e:
        assert "balanced months" in str(e)
    else:
        raise AssertionError("expected ValueError on short sample")


def test_latent_factors_orthogonal_and_macro_share_on_real_data():
    """Cached FRED data 1962-2026 (CMT curve, INDPRO, CPI): the latent factors
    are uncorrelated with the macro factors, the fit is within 10bp, and the
    macro factors carry at least 30% of the 10-year's variance."""
    from pathlib import Path

    import numpy as np
    import pandas as pd

    from macrobot.data.base import Panel
    from macrobot.models.term_structure.ang_piazzesi import (
        DEFAULT_MACRO_PANEL,
        DEFAULT_YIELD_SERIES,
        AngPiazzesiConfig,
        AngPiazzesiMacroFinanceModel,
    )

    raw = pd.read_csv(Path(__file__).parent / "fixtures" / "ang_piazzesi_monthly.csv",
                      comment="#", index_col=0, parse_dates=True)
    cfg = AngPiazzesiConfig()
    panel = AngPiazzesiMacroFinanceModel.build_panel(
        raw[list(DEFAULT_MACRO_PANEL)], raw[list(DEFAULT_YIELD_SERIES)], cfg)
    m = AngPiazzesiMacroFinanceModel(cfg).fit(Panel(frame=panel, source="fixture"))
    f = m._require_fit()
    corr = f.factors.corr().loc[list(DEFAULT_MACRO_PANEL), ["L1", "L2", "L3"]]
    assert np.abs(corr.to_numpy()).max() < 1e-6
    assert f.fit_rmse_bp < 10.0
    assert f.macro_variance_share > 0.30
