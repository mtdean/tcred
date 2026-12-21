"""Consumer delinquency by product: synthetic recovery, the 2006-09 pecking-order
fact and sensitivities on a cached NY Fed fixture, stress ranking, the bureau
loader and the TCRED block. No network."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.models.credit.consumer_delinquency import (
    ConsumerDelinquencyModel,
    load_bureau_sensitivities,
)

FIXTURE = Path(__file__).parent / "fixtures" / "nyfed_delinquency_flows_2003_2026.csv"


@pytest.fixture(scope="module")
def fitted() -> ConsumerDelinquencyModel:
    frame = pd.read_csv(FIXTURE, comment="#", index_col=0, parse_dates=True)
    return ConsumerDelinquencyModel().fit(Panel(frame=frame, source="fixture"))


def test_reproduce_recovers_synthetic_sensitivities():
    assert ConsumerDelinquencyModel().reproduce().passed


def test_mortgages_broke_first_and_most_in_2006_09(fitted):
    """Andersson, Chomsisengphet, Glennon & Li (2013): in the late-2000s bust
    mortgages moved ahead of cards in the order of default."""
    o = fitted.episode_ordering().set_index(["product", "stage"])
    mort, card = o.loc[("mortgage", "serious")], o.loc[("card", "serious")]
    quarters_ahead = (pd.Period(card["first_above"], "Q") - pd.Period(mort["first_above"], "Q")).n
    assert quarters_ahead >= 6
    assert mort["peak_multiple"] > 3 * card["peak_multiple"]
    assert o.loc[("heloc", "serious"), "first_above"] <= mort["first_above"]


def test_unemployment_sensitivities(fitted):
    s = fitted.sensitivities().set_index(["product", "stage"])
    for p in ("mortgage", "card"):
        assert s.loc[(p, "serious"), "beta_d_u"] > 0.3 and s.loc[(p, "serious"), "t_d_u"] > 3
    assert abs(s.loc[("student", "serious"), "t_d_u"]) < 2       # no relationship
    assert s.loc[("auto", "serious"), "t_d_car"] < 0               # used-car prices protect


def test_stress_ranks_by_proportional_rise(fitted):
    st = fitted.stress()
    serious = st[st["stage"] == "serious"]
    assert serious["change_rel_pct"].is_monotonic_decreasing
    calm = fitted.stress({"d_u": 0.0, "d_rw": 0.0, "d_hpi": 0.0, "d_car": 0.0})
    assert np.allclose(calm["change_pp"], 0.0)
    f = fitted.forecast().frame.set_index("variable")["point"]
    assert {"cd_card_serious_beta_u", "cd_mortgage_serious_stress"} <= set(f.index)


def test_forbearance_window_is_excluded(fitted):
    n = fitted.fits[("card", "serious")].n
    frame = fitted.frame.copy()
    frame.loc["2020-06-30", "serious_card"] += 50.0      # a spike inside the window
    refit = ConsumerDelinquencyModel().fit(Panel(frame=frame, source="t"))
    assert refit.fits[("card", "serious")].n == n
    assert refit.fits[("card", "serious")].coefs["d_u"] == pytest.approx(
        fitted.fits[("card", "serious")].coefs["d_u"])


def test_bureau_loader(tmp_path):
    assert load_bureau_sensitivities(tmp_path) == (None, [])
    p = tmp_path / "bureau_sensitivities.csv"
    p.write_text(
        "# placeholder rows\n"
        "product,segment,shock,horizon_q,beta_pp,se_pp,n_consumers,sample_start,sample_end,as_of\n"
        "card,all,unemployment_pp,4,0.71,0.06,812000,2005-01,2026-09,2026-12-18\n"
        "boat,all,unemployment_pp,4,0.71,0.06,812000,2005-01,2026-09,2026-12-18\n"
        "auto,score_lt_660,unemployment_pp,4,0.34,0.05,12,2005-01,2026-09,2026-12-18\n")
    frame, problems = load_bureau_sensitivities(tmp_path)
    assert list(frame["product"]) == ["card"] and frame["beta_pp"].iloc[0] == 0.71
    assert len(problems) == 2 and "boat" in problems[0] and "suppression" in problems[1]
    p.write_text("product,beta_pp\ncard,0.7\n")
    frame, problems = load_bureau_sensitivities(tmp_path)
    assert frame is None and "missing columns" in problems[0]


def test_tcred_block(tmp_path, fitted):
    from macrobot.reporting.tcred import consumer_delinquency_block

    assert consumer_delinquency_block(tmp_path) is None
    for name, art in fitted.artifacts().items():
        art.to_csv(tmp_path / f"{name}.csv")
    block = consumer_delinquency_block(tmp_path)
    assert {r["product"] for r in block["sensitivities"]} >= {"mortgage", "card", "auto"}
    assert block["bureau"] is None and block["stress_shock"]["d_u"] == 2.0


def test_student_loans_held_at_baseline(fitted):
    """No macro relationship (R² 0.00; federal reporting pause 2020-25): stress
    leaves student loans unchanged instead of reading noise as relief."""
    assert not fitted.usable("student", "serious") and fitted.usable("card", "serious")
    st = fitted.stress().set_index(["product", "stage"])
    assert st.loc[("student", "serious"), "change_pp"] == 0.0
    assert st.loc[("card", "serious"), "change_pp"] > 0
    f = fitted.forecast().frame.set_index("variable")["point"]
    assert f["cd_student_serious_usable"] == 0.0 and f["cd_card_serious_usable"] == 1.0
