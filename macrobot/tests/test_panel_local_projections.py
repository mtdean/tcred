"""Panel local projections: coefficient recovery on a synthetic panel, Driscoll-Kraay sanity,
forecasts and OOS plumbing (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.credit.panel_local_projections import (
    PanelLocalProjectionsModel,
    PanelLPConfig,
    driscoll_kraay,
)

Q = pd.date_range("1995-03-31", periods=100, freq="QE")
SPEC = {"core": ("f_credit_gdp_hh",)}


def _synthetic(beta: float = 0.5, n_countries: int = 12, seed: int = 0):
    """x_t (household credit build-up, AR(1)); unemployment rises beta per unit of x 4q later."""
    rng = np.random.default_rng(seed)
    feats, levels = [], {}
    for i in range(n_countries):
        cc = "Z" + "ABCDEFGHIJKLMNOP"[i]
        x = np.zeros(len(Q))
        for t in range(1, len(Q)):
            x[t] = 0.9 * x[t - 1] + rng.normal()
        u = np.zeros(len(Q))
        u[0] = 5 + i * 0.3
        for t in range(1, len(Q)):
            drive = beta * (x[t - 4] - x[t - 5]) / 1.0 if t >= 5 else 0.0
            u[t] = u[t - 1] + drive + rng.normal(0, 0.1)
        feats.append(pd.DataFrame({"country": cc, "quarter": Q, "f_credit_gdp_hh": x}))
        levels[(cc, "unemp")] = pd.Series(u, index=Q)
    return pd.concat(feats, ignore_index=True), pd.DataFrame(levels)


def _model(**kw) -> PanelLocalProjectionsModel:
    cfg = PanelLPConfig(specs=SPEC, targets=("unemp",), horizons=8, lags=2, min_countries=5,
                        oos_start_year=2010, oos_horizons=(4,), **kw)
    return PanelLocalProjectionsModel(cfg)


def test_lp_recovers_the_cumulative_response():
    feats, levels = _synthetic(beta=0.5)
    m = _model().fit_data(feats, levels)
    irf = m.irf.set_index("h")
    # x_t moves u from t+4 onward by beta * (x_t - x_{t-1}); with persistent x the cumulative
    # response y_{t+h} - y_{t-1} to a 1-SD x is positive from h=4 and roughly flat after
    assert irf.loc[1, "beta"] < irf.loc[6, "beta"]
    assert irf.loc[6, "t"] > 3
    assert (irf["countries"] == 12).all()
    null = _model().fit_data(*_synthetic(beta=0.0, seed=1))
    assert abs(null.irf.set_index("h").loc[6, "t"]) < 3


def test_driscoll_kraay_matches_white_without_dependence():
    rng = np.random.default_rng(2)
    n = 2000
    X = rng.normal(size=(n, 2))
    e = rng.normal(size=n)
    t = np.arange(n)  # one observation per period, bandwidth 0 -> White
    V = driscoll_kraay(X, e, t, bandwidth=0)
    XtX_inv = np.linalg.inv(X.T @ X)
    white = XtX_inv @ (X.T * e**2) @ X @ XtX_inv
    assert np.allclose(V, white)


def test_forecasts_and_oos_tables():
    feats, levels = _synthetic(beta=0.5)
    m = _model().fit_data(feats, levels)
    cf = m.country_forecasts()
    assert set(cf["h"]) == set(range(1, 9)) and cf["country"].nunique() == 12
    f = m.forecast()
    assert set(f.frame["horizon"]) == {4, 8}
    o = m.oos()
    assert {"rel_fe", "rel_pooled", "rel_dynamics"} <= set(o.columns) and len(o) == 1
    assert o["rel_pooled"].iloc[0] < 1.0  # the build-up signal is real in this DGP


def test_boom_hinge_picks_up_convex_losses():
    rng = np.random.default_rng(5)
    feats, levels = [], {}
    for i in range(12):
        cc = "Z" + "ABCDEFGHIJKLMNOP"[i]
        x = np.zeros(len(Q))
        for t in range(1, len(Q)):
            x[t] = 0.9 * x[t - 1] + rng.normal()
        u = np.full(len(Q), 5.0)
        for t in range(4, len(Q)):
            u[t] = u[t - 1] + 0.3 * max(x[t - 4] - 2.0, 0) - 0.3 * max(x[t - 5] - 2.0, 0) \
                + rng.normal(0, 0.05)
        feats.append(pd.DataFrame({"country": cc, "quarter": Q, "f_credit_gdp_hh": x}))
        levels[(cc, "unemp")] = pd.Series(u, index=Q)
    from macrobot.models.credit.panel_local_projections import HINGE

    cfg = PanelLPConfig(specs={"boom": ("f_credit_gdp_hh", HINGE)}, targets=("unemp",),
                        horizons=6, lags=2, min_countries=5)
    m = PanelLocalProjectionsModel(cfg).fit_data(pd.concat(feats, ignore_index=True),
                                                 pd.DataFrame(levels))
    hinge = m.irf[(m.irf["regressor"] == HINGE) & (m.irf["h"] == 5)].iloc[0]
    assert hinge["beta"] > 0 and hinge["t"] > 2


def test_jst_annual_lp_runs_and_signs():
    from macrobot.models.credit.panel_local_projections import jst_lp

    rng = np.random.default_rng(7)
    rows = []
    isos = ["USA", "GBR", "FRA", "DEU", "ITA", "ESP", "JPN", "CAN", "AUS", "SWE"]
    for iso in isos:
        thh = 30.0
        g = 100.0
        hh_path, gdp_path = [], []
        for _ in range(1950, 2021):
            thh = max(5.0, thh + rng.normal(0, 2))
            hh_path.append(thh)
        hh = np.array(hh_path)
        d3 = np.r_[np.zeros(3), hh[3:] - hh[:-3]]
        for t in range(len(hh)):
            g *= np.exp(0.02 - 0.002 * (d3[t - 3] if t >= 3 else 0) + rng.normal(0, 0.005))
            gdp_path.append(g)
        years = np.arange(1950, 2021)
        n = len(years)
        rows.append(pd.DataFrame({"iso": iso, "year": years, "thh": hh,
                                  "tbus": 50.0 + rng.normal(0, 1, n), "gdp": 100.0,
                                  "hpnom": np.exp(rng.normal(0, 0.05, n).cumsum()),
                                  "cpi": 1.0, "rgdpbarro": gdp_path,
                                  "unemp": 5 + rng.normal(0, 0.3, n)}))
    r = jst_lp(pd.concat(rows, ignore_index=True), horizons=4)
    x = r[(r["target"] == "rgdp") & (r["spec"] == "base") & (r["regressor"] == "f_hh_loans_gdp_d3")]
    assert x.set_index("h").loc[4, "beta"] < 0 and x.set_index("h").loc[4, "t"] < -2
    assert (r["countries"] == 10).all()


def test_credit_bites_back_events_and_paths():
    from macrobot.models.credit.panel_local_projections import credit_bites_back, recession_events

    rng = np.random.default_rng(11)
    rows = []
    for iso in ["USA", "GBR", "FRA", "DEU", "ITA", "ESP"]:
        years = np.arange(1950, 2009)
        g = 0.02 + rng.normal(0, 0.02, len(years))
        crisis = np.zeros(len(years), dtype=int)
        crisis[rng.choice(len(years) - 6, 2, replace=False)] = 1
        for i in np.where(crisis)[0]:
            g[i:i + 3] -= 0.04          # crises deepen the following recession
        loans = 50 * np.exp(np.cumsum(rng.normal(0.03, 0.02, len(years))))
        rows.append(pd.DataFrame({"iso": iso, "year": years,
                                  "rgdpbarro": 100 * np.exp(np.cumsum(g)), "tloans": loans,
                                  "gdp": 100 * np.exp(np.cumsum(g)), "crisisJST": crisis}))
    raw = pd.concat(rows, ignore_index=True)
    ev = recession_events(raw)
    assert len(ev) > 20 and ev["financial"].any() and (~ev["financial"]).any()
    assert abs(ev["excess_credit"].mean()) < 1e-9
    r = credit_bites_back(raw)
    p = r["paths"].set_index("h")
    assert set(p.index) == {1, 2, 3, 4, 5} and p.loc[3, "b_financial"] < p.loc[3, "b_normal"]
