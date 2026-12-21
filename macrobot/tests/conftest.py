"""Shared fixtures. Synthetic yield curves so tests never touch the network."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from macrobot.config import SETTINGS


@pytest.fixture(autouse=True)
def _isolated_forecast_dir(tmp_path_factory):
    """Point SETTINGS.forecast_dir at a temp dir for every test.

    Code paths that default to `SETTINGS.forecast_dir` (the TCRED export in
    `update_forecasts`, the store, vintage snapshots, side CSVs) otherwise read
    and overwrite the real `data/forecasts/` artifacts during `pytest`.
    SETTINGS is a frozen dataclass, hence `object.__setattr__`.

    The same goes for `SETTINGS.desk_private_dir`: tests must not pick up the
    desk's private marks or deals, so it points at an empty temp dir.
    """
    originals = (SETTINGS.forecast_dir, SETTINGS.desk_private_dir)
    object.__setattr__(SETTINGS, "forecast_dir", tmp_path_factory.mktemp("forecasts"))
    object.__setattr__(SETTINGS, "desk_private_dir", tmp_path_factory.mktemp("desk_private"))
    try:
        yield
    finally:
        object.__setattr__(SETTINGS, "forecast_dir", originals[0])
        object.__setattr__(SETTINGS, "desk_private_dir", originals[1])


def _ns_loadings(maturities: np.ndarray, lam: float = 0.0609) -> np.ndarray:
    """Nelson-Siegel level/slope/curvature loadings (maturities in months)."""
    t = maturities.astype(float)
    lt = lam * t
    level = np.ones_like(t)
    slope = (1 - np.exp(-lt)) / lt
    curv = slope - np.exp(-lt)
    return np.column_stack([level, slope, curv])  # N x 3


@pytest.fixture
def synthetic_curve():
    """A consecutive monthly maturity grid driven by 3 persistent NS factors + noise.

    Returns a DataFrame: index=month-end dates, columns=maturities 1..60 (months),
    values = annualized yields in percent. Flexible enough that an affine model fits well.
    """
    rng = np.random.default_rng(20260529)
    T, n_max = 240, 60
    maturities = np.arange(1, n_max + 1)
    loads = _ns_loadings(maturities)

    # Persistent VAR(1) factors (level, slope, curvature), annualized-percent scale.
    Phi = np.diag([0.99, 0.95, 0.90])
    mu = np.array([4.5, -1.0, 0.5]) @ (np.eye(3) - Phi)  # so means ~ [4.5,-1.0,0.5]
    shocks = rng.normal(scale=[0.15, 0.20, 0.30], size=(T, 3))
    f = np.zeros((T, 3))
    f[0] = [4.5, -1.0, 0.5]
    for t in range(1, T):
        f[t] = mu + Phi @ f[t - 1] + shocks[t]

    yields = f @ loads.T + rng.normal(scale=0.02, size=(T, n_max))  # small obs noise
    dates = pd.date_range("2006-01-31", periods=T, freq="ME")
    return pd.DataFrame(yields, index=dates, columns=maturities)
