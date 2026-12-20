"""Global vs local factor model: recovery on a synthetic two-level panel, GFC check plumbing."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.credit.global_local_factors import (
    GlobalLocalConfig,
    GlobalLocalFactorModel,
    fit_block,
    variance_shares,
)

Q = pd.date_range("1995-03-31", periods=120, freq="QE")


def _panel(seed: int = 0, n_countries: int = 15, n_series: int = 3, world_sd: float = 1.0):
    rng = np.random.default_rng(seed)
    T = len(Q)

    def ar1(rho: float) -> np.ndarray:
        x = np.zeros(T)
        for t in range(1, T):
            x[t] = rho * x[t - 1] + rng.normal()
        return (x - x.mean()) / x.std()

    G = ar1(0.9)
    cols, Ls = {}, {}
    for i in range(n_countries):
        cc = "Z" + "ABCDEFGHIJKLMNOPQRST"[i]
        L = ar1(0.8)
        Ls[cc] = L
        for k in range(n_series):
            y = world_sd * 0.7 * G + 0.7 * L + rng.normal(0, 0.5, T)
            y[: rng.integers(0, 20)] = np.nan          # ragged starts
            cols[f"{cc}|s{k}"] = y
    Y = pd.DataFrame(cols, index=Q)
    country_of = pd.Series({c: c.split("|")[0] for c in Y.columns})
    return Y, country_of, pd.Series(G, index=Q), pd.DataFrame(Ls, index=Q)


def test_recovers_world_and_country_factors():
    Y, country_of, G, L = _panel()
    fit = fit_block(Y, country_of, GlobalLocalConfig())
    ok = fit.G.notna()
    assert abs(np.corrcoef(fit.G[ok], G[ok])[0, 1]) > 0.9
    assert np.corrcoef(fit.G[ok], G[ok])[0, 1] > 0               # sign normalised
    c = [np.corrcoef(fit.L[cc].dropna(), L[cc][fit.L[cc].notna()])[0, 1] for cc in L.columns]
    assert np.median(c) > 0.85
    sh = variance_shares(fit)
    # truth: world 0.49 / country 0.49 / noise 0.25 of 1.23 -> ~0.4 / 0.4 / 0.2
    assert 0.25 < sh["world"].mean() < 0.55 and 0.25 < sh["country_share"].mean() < 0.55


def test_single_series_countries_get_no_country_factor():
    Y, country_of, _, _ = _panel(n_series=1)
    fit = fit_block(Y, country_of, GlobalLocalConfig())
    assert fit.L.shape[1] == 0 and (fit.b == 0).all()


def test_model_outputs_from_signals():
    rng = np.random.default_rng(3)
    rows = []
    G = np.sin(np.arange(len(Q)) / 6)
    G[56:60] += 3  # a global stress spike in 2009
    for i in range(10):
        cc = "Z" + "ABCDEFGHIJ"[i]
        for concept in ("unemployment:HH", "npl_ratio:HH"):
            z = 0.8 * G + rng.normal(0, 0.5, len(Q))
            rows.append(pd.DataFrame({"country": cc, "cycle": "household", "group": "realised",
                                      "indicator": f"{concept}:X_{cc}", "quarter": Q, "z": z}))
    m = GlobalLocalFactorModel().fit_signals(pd.concat(rows, ignore_index=True))
    assert list(m.fits) == [("household", "stress")]
    assert m.world().columns.tolist() == ["household_stress"]
    assert not m.attribution().empty and not m.shares().empty
    wl = m.world_latest()
    assert wl["countries"].iloc[0] == 10
    f = m.forecast()
    assert "glf_world_household_stress" in set(f.frame["variable"])
    rep = m.reproduce()   # household peaks in 2009; corporate block missing -> 0.5
    assert rep.achieved == 0.5
