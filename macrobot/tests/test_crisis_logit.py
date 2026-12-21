"""Crisis logit: outcome construction, post-crisis exclusion, fit and scoring (offline)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from macrobot.models.credit.crisis_logit import (
    CrisisLogitConfig,
    CrisisLogitModel,
    jst_crisis_frame,
)

ISOS = ["USA", "GBR", "FRA", "DEU", "ITA", "ESP", "JPN", "CAN", "AUS", "SWE", "NOR", "DNK"]


def _jst(seed: int = 0) -> pd.DataFrame:
    """Synthetic JST-like panel where crises follow credit booms."""
    rng = np.random.default_rng(seed)
    rows = []
    for iso in ISOS:
        years = np.arange(1900, 2019)
        n = len(years)
        g = rng.normal(0.03, 0.04, n)
        boom = np.convolve(g, np.ones(3), "same")
        p = 1 / (1 + np.exp(-(-4.0 + 25 * (boom - 0.09))))
        crisis = (rng.random(n) < p).astype(int)
        loans = 100 * np.exp(np.cumsum(g))
        rows.append(pd.DataFrame({"iso": iso, "year": years, "tloans": loans, "thh": loans * 0.4,
                                  "tbus": loans * 0.6, "gdp": 100 * np.exp(0.02 * np.arange(n)),
                                  "cpi": 1.0, "hpnom": np.exp(rng.normal(0, 0.05, n).cumsum()),
                                  "crisisJST": crisis}))
    return pd.concat(rows, ignore_index=True)


def test_outcome_window_and_post_crisis_exclusion():
    raw = pd.DataFrame({"iso": "USA", "year": np.arange(1990, 2010), "tloans": 100.0,
                        "thh": 40.0, "tbus": 60.0, "gdp": 100.0, "cpi": 1.0, "hpnom": 1.0,
                        "crisisJST": 0})
    raw.loc[raw["year"] == 2000, "crisisJST"] = 1
    f = jst_crisis_frame(raw, horizon=2, post_crisis=4).set_index("year")
    assert f.loc[1998, "y"] == 1 and f.loc[1999, "y"] == 1 and f.loc[1997, "y"] == 0
    assert not set(range(2000, 2005)) & set(f.index)          # crisis year + 4 dropped
    assert np.isnan(f.loc[2008, "y"])                          # window runs past the data


def test_fit_evaluate_and_score():
    m = CrisisLogitModel(CrisisLogitConfig(oos_start=1960, oos_min_crises=10)).fit_jst(_jst())
    ev = m.evaluation().set_index("spec")
    assert ev.loc["st", "auc_in_sample"] > 0.6
    coef = m.coefficients()
    lag_sum = coef[(coef["spec"] == "st") & coef["variable"].str.startswith("dl_")]["coef"].sum()
    assert lag_sum > 0
    q = pd.DataFrame({"country": ["US", "GB", "FR"] * 2,
                      "quarter": pd.to_datetime(["2026-06-30"] * 3 + ["2026-09-30"] * 3),
                      "f_credit_gdp_hh": [1, 0, -1, 2, 0, -1.0],
                      "f_credit_gdp_nfc": [1, 0, -1, 2, 0, -1.0],
                      "f_hpi_real_yoy_hh": [0.0] * 6})
    s = m.score_quarterly(q, "scoring")
    assert list(s["country"]) == ["US", "GB", "FR"]           # more build-up -> higher p
    assert (s["quarter"] == pd.Timestamp("2026-09-30")).all()
    m.scores = s
    assert set(m.forecast().frame["variable"]) == {"crisis_p_US", "crisis_p_GB", "crisis_p_FR"}
