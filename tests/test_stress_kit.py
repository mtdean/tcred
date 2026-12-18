"""Stress kit: the reference what-if equals the authoritative scenario engine."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from macrobot.forecasts.store import ForecastStore
from macrobot.models.base import Forecast
from macrobot.reporting.tcred import tcred_views_payload
from macrobot.synthesis.scenario_link import flatten_linked
from macrobot.synthesis.stress_kit import default_inputs, stress_response


def _fc(model_id, rows, lower=None, upper=None):
    return Forecast(model_id=model_id, frame=pd.DataFrame(
        [{"variable": v, "horizon": h, "point": p,
          "lower": p - 0.3 if lower is None else lower,
          "upper": p + 0.3 if upper is None else upper} for v, h, p in rows]))


def _store(tmp_path) -> ForecastStore:
    s = ForecastStore(tmp_path / "f.parquet")
    for mid in ("acm_term_structure", "diebold_li_dns"):
        s.append(_fc(mid, [(f"y_{n}m", h, v + 0.02 * h) for n, v in ((60, 4.6), (120, 4.9))
                           for h in range(13)]))
    spread = [("fv_coef_logvix", 0, 0.37), ("fv_coef_slope", 0, 0.13),
              ("fv_coef_rate", 0, -0.06), ("fv_vix_now", 0, 20.0), ("oas_gap_z", 0, -1.5)]
    for tag, s0, fair in (("hy", 3.3, 4.2), ("ig", 0.9, 1.1)):
        spread += [(f"{tag}_oas_h{h}", h, s0 + 0.01 * h) for h in range(13)]
        spread += [(f"{tag}_oas_p05_h{h}", h, s0 * 0.7) for h in range(1, 13)]
        spread += [(f"{tag}_oas_p95_h{h}", h, s0 * 1.8) for h in range(1, 13)]
        spread += [(f"{tag}_oas_fairvalue", 0, fair), (f"{tag}_oas_gap", 0, s0 - fair),
                   (f"{tag}_vol_scale", 0, 1.3)]
    spread += [("hy_prob_widen_100bp", 12, 0.2), ("hy_prob_tighten_50bp", 12, 0.2),
               ("ig_prob_widen_30bp", 12, 0.2), ("ig_prob_tighten_15bp", 12, 0.2)]
    s.append(_fc("credit_spread", spread))
    s.append(_fc("default_cycle", [(f"default_rate_h{q}", q, 0.6 + 0.04 * q) for q in range(9)]
                 + [("default_rate_4q_change", 4, 0.16)]))
    s.append(_fc("consumer_credit_cycle",
                 [(f"default_rate_h{q}", q, 3.8 + 0.05 * q) for q in range(9)]))
    s.append(_fc("volatility", [("rates_vol_h0", 0, 95.0), ("rates_vol_uncond", 0, 100.0)]))
    s.append(_fc("funding_stress", [("funding_stress_z", 0, -0.2)]))
    s.append(_fc("stress_satellites", [
        ("sat_spread_d_vix", 0, 0.067), ("sat_spread_d_u", 0, 0.03),
        ("sat_spread_d_slope", 0, 0.07), ("sat_corp_loss_d_u", 0, 0.12),
        ("sat_corp_loss_d_baa", 0, 0.15), ("sat_consumer_loss_d_u", 0, 0.074),
        ("sat_consumer_loss_sloos_card", 0, 0.042),
        ("sat_hy_per_baa", 0, 4.0), ("sat_ig_per_baa", 0, 1.0),
        ("sat_rates_vol_d_vix", 0, 0.02), ("sat_funding_d_vix", 0, 0.05),
        ("sat_spread_d_log_rvol", 0, 0.28), ("sat_spread_d_funding_z", 0, 0.08),
        ("sat_corp_loss_sloos_ci", 0, 0.008), ("sat_ebitda_d_u", 0, -2.5)]))
    abf = []
    for key, coefs, r2, level in (
            ("cards", {"d_u": 0.6, "sloos_card": 0.03}, 0.5, 3.8),
            ("auto", {"d_u": 0.05, "p_car": -0.025}, 0.24, 3.0),
            ("student", {"d_u": -0.05}, 0.0, 7.7),
            ("resi", {"d_u": 0.2, "p_hpi": -0.01}, 0.4, 0.1),
            ("hpi", {"d_u": -3.0}, 0.3, 330.0), ("car", {"d_u": -2.0}, 0.1, 180.0),
            ("oil", {"d_u": -7.5, "d_vix": -0.8}, 0.1, 100.0), ("gas", {"d_u": -15.0}, 0.1, 3.0),
            ("cre_price", {"d_u": -5.0}, 0.3, 300.0)):
        abf += [(f"abf_{key}_{reg}", 0, b) for reg, b in coefs.items()]
        abf += [(f"abf_{key}_t_{reg}", 0, 3.0) for reg in coefs]
        abf += [(f"abf_{key}_r2", 0, r2), (f"abf_{key}_n", 0, 100.0),
                (f"abf_{key}_level", 0, level),
                (f"abf_{key}_mean", 0, 4.0 if key == "cards" else 0.4),
                (f"abf_{key}_usable", 0, float(r2 >= 0.05))]
    s.append(_fc("abf_collateral", abf))
    seg = []
    for key, coefs, r2, level in (
            ("st_tx_u", {"d_u": 0.9}, 0.85, 4.4), ("st_tx_hpi", {"p_hpi": 0.4}, 0.35, 500.0),
            ("st_ca_u", {"d_u": 1.3}, 0.9, 5.1), ("st_ca_hpi", {"p_hpi": 1.5}, 0.9, 900.0),
            ("st_tx", {"u_tx": 0.3, "h_tx": 0.0}, 0.24, 3.5),
            ("st_ca", {"u_ca": 0.6, "h_ca": -0.04}, 0.39, 1.9),
            ("age_cc_1829", {"d_u": 0.3}, 0.03, 9.8), ("age_cc_4049", {"d_u": 0.96}, 0.4, 7.3),
            ("age_mortgage_4049", {"d_u": 0.75, "p_hpi": -0.006}, 0.49, 1.6),
            ("st_tx_auto", {"u_tx": 0.5, "p_car": 0.0}, 0.41, 12.3),
            ("score_auto_nonprime", {"d_u": 0.75, "p_car": 0.0}, 0.4, 26.5),
            ("score_auto_prime", {"d_u": 0.0, "p_car": 0.0}, 0.0, 0.7),
            ("mix_subprime", {"d_u": 0.26}, 0.12, 15.8)):
        seg += [(f"seg_{key}_{reg}", 0, b) for reg, b in coefs.items()]
        seg += [(f"seg_{key}_t_{reg}", 0, 3.0) for reg in coefs]
        seg += [(f"seg_{key}_r2", 0, r2), (f"seg_{key}_n", 0, 90.0),
                (f"seg_{key}_level", 0, level), (f"seg_{key}_mean", 0, level),
                (f"seg_{key}_usable", 0, float(r2 >= 0.05))]
    s.append(_fc("consumer_segments", seg))
    metro = []
    for key, b_u, b_hpi, r2 in (("m100_mort", 0.6, -0.02, 0.5), ("m100_auto", 0.3, None, 0.3),
                                ("m200_auto", 0.4, None, 0.01)):
        metro += [(f"metro_{key}_d_u", 0, b_u), (f"metro_{key}_r2", 0, r2),
                  (f"metro_{key}_level", 0, 2.0), (f"metro_{key}_usable", 0, float(r2 >= 0.05))]
        if b_hpi is not None:
            metro.append((f"metro_{key}_p_hpi", 0, b_hpi))
    s.append(_fc("consumer_metros", metro))
    s.append(_fc("policy_path", [(f"policy_rate_h{h}", h, 3.9 + 0.01 * h) for h in range(13)]))
    fl = [(v, h, x) for h in range(37) for v, x in (("base_rate", 4.0 + 0.01 * h),
                                                     ("coupon", 9.25 + 0.01 * h))]
    fl += [("cfg_spread_pct", 0, 5.25), ("cfg_sofr_floor_pct", 0, 0.75),
           ("cfg_leverage_median", 0, 5.5), ("cfg_leverage_log_sd", 0, 0.45),
           ("cfg_ebitda_growth_pct", 0, 3.0)]
    s.append(_fc("floating_rate_credit", fl))
    # linked models (synthesis.scenario_link)
    s.append(_fc("unemployment_direct", [("unrate_h0", 0, 4.0), ("unrate_h12", 12, 4.1)]))
    s.append(_fc("consumer_delinquency", [
        ("cd_card_serious_level", 0, 6.0), ("cd_card_serious_beta_u", 0, 0.5),
        ("cd_card_serious_beta_rw", 0, 0.3),
        ("cd_mortgage_serious_level", 0, 1.5), ("cd_mortgage_serious_beta_u", 0, 0.9),
        ("cd_mortgage_serious_beta_rw", 0, -0.1), ("cd_mortgage_serious_beta_hpi", 0, 0.02),
        ("cd_auto_serious_level", 0, 3.0), ("cd_auto_serious_beta_u", 0, 0.02),
        ("cd_auto_serious_beta_car", 0, -0.02),
        ("cd_student_serious_level", 0, 7.7), ("cd_student_serious_beta_u", 0, -0.08),
        ("cd_student_serious_usable", 0, 0.0)]))
    s.append(_fc("consumer_spending", [
        ("cs_discretionary_beta_u", 0, -2.0), ("cs_discretionary_beta_rw", 0, 0.7),
        ("cs_essential_beta_u", 0, -0.4), ("cs_essential_beta_rw", 0, 0.25)]))
    s.append(_fc("cre_cycle", [("cre_dq_h0", 0, 1.5), ("cre_dq_h4", 4, 1.3),
                               ("cre_sat_price_chg4", 0, -0.005), ("cre_sat_sloos", 0, 0.01)]))
    s.append(_fc("corporate_coverage", [
        ("cc_mm_icr", 0, 4.6), ("cc_mm_rate_pct", 0, 7.3), ("cc_mm_beta", 0, 0.47),
        ("cc_10_icr", 0, 7.0), ("cc_10_rate_pct", 0, 4.9), ("cc_10_beta", 0, 0.21)]))
    return s


@pytest.fixture
def kit(tmp_path, monkeypatch):
    monkeypatch.setattr("macrobot.reporting.tcred.soft_data_block", lambda *a, **k: None)
    payload = tcred_views_payload(_store(tmp_path))
    assert "stress_kit" in payload
    return json.loads(json.dumps(payload["stress_kit"]))        # as the client receives it


def test_kit_is_json_and_has_all_paths(kit):
    for key in ("policy", "ust10", "hy", "ig", "corp_loss", "card_loss", "sofr"):
        assert kit["paths"][key] is not None, key
    assert len(kit["paths"]["h"]) == 13 and kit["floating"]["leverage_median"] == 5.5
    assert [p["name"] for p in kit["presets"]][0] == "baseline"


def test_reference_matches_authoritative_engine_on_every_preset(kit):
    assert len(kit["checks"]) >= 5
    for chk in kit["checks"]:
        got = stress_response(kit, chk["inputs"])
        exp = chk["expected"]
        assert got["stance"]["stance"] == exp["stance"], chk["name"]
        assert got["stance"]["score"] == pytest.approx(exp["score"])
        for tag in ("hy", "ig"):
            assert got["total_return"][tag]["total_return"] == pytest.approx(
                exp[f"{tag}_total_return"], abs=1e-9), (chk["name"], tag)


def test_zero_shock_reproduces_baseline_paths(kit):
    base = stress_response(kit)
    assert base["paths"]["hy"]["median"] == pytest.approx(kit["paths"]["hy"]["median"])
    assert base["paths"]["corp_loss"] == pytest.approx(kit["paths"]["corp_loss"])
    assert base["deltas"]["vol_mult"] == 1.0
    assert all(v == 0 for k, v in base["deltas"].items()
               if k not in ("d_hy_fair_value_pp", "vol_mult"))


def test_vix_shock_moves_volatility_and_funding_votes(kit):
    calm = stress_response(kit)["stance"]
    hit = stress_response(kit, {"vix": 30.0})
    assert hit["deltas"]["vol_mult"] == pytest.approx(2.718281828 ** 0.6)
    assert hit["deltas"]["d_funding_z"] == pytest.approx(1.5)
    assert calm["volatility"] != "elevated" and hit["stance"]["volatility"] == "elevated"
    assert hit["stance"]["funding"] == "elevated"


def test_shock_timing_and_direction(kit):
    x = {**default_inputs(), "unrate_pp": 2.0, "vix": 15.0, "sloos": 30.0, "ebitda_pct": -15.0}
    base, fast, slow = (stress_response(kit), stress_response(kit, x, phase_months=1),
                        stress_response(kit, x, phase_months=12))
    d = fast["deltas"]
    assert d["d_hy_oas_pp"] > d["d_ig_oas_pp"] > 0 and d["d_card_loss_pp"] > 0
    # Fast shock: fully in the spread by month 1; slow: only at month 12; same endpoint.
    hy_b, hy_f, hy_s = (r["paths"]["hy"]["median"] for r in (base, fast, slow))
    assert hy_f[1] - hy_b[1] == pytest.approx(d["d_hy_oas_pp"])
    assert hy_s[6] - hy_b[6] == pytest.approx(d["d_hy_oas_pp"] / 2)
    assert hy_f[12] == pytest.approx(hy_s[12])
    # Losses move linearly to the 12m change; coverage worsens with the EBITDA hit.
    assert fast["paths"]["corp_loss"][6] - base["paths"]["corp_loss"][6] == pytest.approx(
        d["d_corp_loss_pp"] / 2)
    assert fast["paths"]["share_icr_lt_1"][12] > base["paths"]["share_icr_lt_1"][12]
    assert fast["total_return"]["hy"]["total_return"] < base["total_return"]["hy"]["total_return"]


def test_every_input_moves_a_path(kit):
    """No dead sliders: each input, moved alone, changes at least one path."""
    base = stress_response(kit)
    for spec in kit["inputs"]:
        r = stress_response(kit, {spec["key"]: spec["max"]})
        moved = [k for k, v in r["paths"].items() if v != base["paths"][k]]
        moved += [k for k, v in r["abf"].items() if v != base["abf"][k]]
        moved += [k for k, v in flatten_linked(r["linked"]).items()
                  if v != flatten_linked(base["linked"])[k]]
        assert moved, spec["key"]


def test_linked_models_match_the_scenario_library(kit, tmp_path, monkeypatch):
    """A preset's slider settings reproduce that scenario's linked results
    (Scenario Chain row), and the checks ship them for the client mirror."""
    from macrobot.synthesis.views import SCENARIO_LIBRARY, scenario_impact

    store = _store(tmp_path / "s")
    for chk in kit["checks"]:
        assert "expected_linked" in chk
        sc = next(x for x in SCENARIO_LIBRARY if x.name == chk["name"])
        lk = scenario_impact(store, sc).linked
        want = flatten_linked({"unemployment": lk.unemployment, "delinquency": lk.delinquency,
                               "spending": lk.spending, "cre": lk.cre, "coverage": lk.coverage})
        got = flatten_linked(stress_response(kit, chk["inputs"])["linked"])
        assert got.keys() == want.keys()
        for k in want:
            assert got[k] == pytest.approx(want[k], rel=1e-9, abs=1e-12), (chk["name"], k)


def test_linked_sliders_move_the_right_models(kit):
    base = flatten_linked(stress_response(kit)["linked"])
    rw = flatten_linked(stress_response(kit, {"real_wage_pct": -4.0})["linked"])
    assert rw["sp:discretionary"] < base["sp:discretionary"]
    assert rw["dq:card:serious"] < base["dq:card:serious"]      # card β_rw > 0 in the store
    assert rw["cre:scenario_4q"] == base["cre:scenario_4q"]
    cre = flatten_linked(stress_response(kit, {"cre_price_pct": -30.0})["linked"])
    assert cre["cre:scenario_4q"] > base["cre:scenario_4q"]
    assert cre["sp:discretionary"] == base["sp:discretionary"]
    hike = flatten_linked(stress_response(kit, {"policy_bp": 200.0})["linked"])
    assert hike["cov:MM"] < base["cov:MM"]
    jobs = flatten_linked(stress_response(kit, {"unrate_pp": 3.0})["linked"])
    assert jobs["dq:student:serious"] == base["dq:student:serious"] == 7.7


def test_rates_vol_and_funding_overlays_reach_spreads(kit):
    base = stress_response(kit)
    vol = stress_response(kit, {"vol_mult": 2.0})
    assert vol["deltas"]["d_hy_oas_pp"] == pytest.approx(4.0 * 0.28 * 0.6931471806)
    assert vol["total_return"]["hy"]["total_return"] < base["total_return"]["hy"]["total_return"]
    width = lambda r: r["paths"]["ust10_band"]["hi"][-1] - r["paths"]["ust10_band"]["lo"][-1]  # noqa: E731
    assert width(vol) == pytest.approx(2.0 * width(base))
    fund = stress_response(kit, {"funding_z": 2.0})
    assert fund["deltas"]["d_hy_oas_pp"] == pytest.approx(4.0 * 0.08 * 2.0)
    # bank tightening reaches corporate losses, not only cards
    assert stress_response(kit, {"sloos": 50.0})["deltas"]["d_corp_loss_pp"] == pytest.approx(0.4)


def test_spread_fan_keeps_proportional_width(kit):
    base, r = stress_response(kit), stress_response(kit, {"vix": 20.0}, phase_months=1)
    for k in ("p16", "p84"):
        assert r["paths"]["hy"][k][-1] / r["paths"]["hy"]["median"][-1] == pytest.approx(
            base["paths"]["hy"][k][-1] / base["paths"]["hy"]["median"][-1])


def test_unemployment_lowers_ebitda_and_coverage(kit):
    base = stress_response(kit)
    r = stress_response(kit, {"unrate_pp": 2.0})
    assert r["deltas"]["d_ebitda_pct"] == pytest.approx(-5.0)
    assert r["paths"]["share_icr_lt_1"][-1] > base["paths"]["share_icr_lt_1"][-1]
    both = stress_response(kit, {"unrate_pp": 2.0, "ebitda_pct": -10.0})
    assert both["deltas"]["d_ebitda_pct"] == pytest.approx(-15.0)


def test_abf_losses_follow_unemployment_and_collateral_prices(kit):
    base = stress_response(kit)["abf"]
    assert all(v["delta"] == 0.0 for v in base.values())
    r = stress_response(kit, {"unrate_pp": 2.0, "sloos": 10.0})["abf"]
    assert r["cards"]["delta"] == pytest.approx(0.6 * 2.0 + 0.03 * 10.0)
    assert r["cards"]["stressed"] == pytest.approx(3.8 + 1.5)
    assert r["hpi"]["delta"] == pytest.approx(-6.0) and r["hpi"]["stressed"] is None
    # implied collateral-price moves feed the loss equations …
    assert r["resi"]["delta"] == pytest.approx(0.2 * 2.0 - 0.01 * -6.0)
    assert r["auto"]["delta"] == pytest.approx(0.05 * 2.0 - 0.025 * -4.0)
    # … and the sliders add on top
    x = stress_response(kit, {"car_pct": -20.0, "oil_pct": -30.0, "vix": 10.0})["abf"]
    assert x["auto"]["delta"] == pytest.approx(0.5)
    assert x["oil"]["delta"] == pytest.approx(-30.0 - 8.0)
    assert x["gas"]["delta"] == pytest.approx(-30.0)


def test_unusable_abf_equation_applies_no_shock(kit):
    student = next(c for c in kit["abf"]["classes"] if c["key"] == "student")
    assert student["usable"] is False
    r = stress_response(kit, {"unrate_pp": 5.0})["abf"]["student"]
    assert r["delta"] == 0.0 and r["stressed"] == pytest.approx(7.7)
    assert all("expected_abf" in c for c in kit["checks"])


def _structure(res, key):
    return next(s for s in res["abf_structures"] if s["key"] == key)


def test_structures_untouched_at_baseline(kit):
    for s in stress_response(kit)["abf_structures"]:
        assert all(t["used"] == pytest.approx(0.0) and t["status"] == "intact"
                   for t in s["tranches"])
        assert all(t["stressed"] == pytest.approx(t["base"]) for t in s["tranches"])


def test_loss_multiple_structure_under_stress(kit):
    r = stress_response(kit, {"unrate_pp": 2.0, "sloos": 10.0})
    cards = _structure(r, "card_trust")
    # Δ1.5pp on max(level 3.8, mean 4.0); revolving → full multiple
    assert cards["life_multiple"] == pytest.approx(1 + 1.5 / 4.0)
    aaa, bbb = cards["tranches"][0], cards["tranches"][-1]
    assert aaa["used"] == pytest.approx(0.375 / 3.5) and aaa["status"] == "intact"
    assert bbb["used"] == pytest.approx(0.375) and bbb["status"] == "eroding"
    assert bbb["stressed"] == pytest.approx(2.0 / 1.375)
    # long deals absorb only stress_years / WAL of the annual stress
    nq = _structure(r, "non_qm")
    assert nq["life_multiple"] == pytest.approx(1 + (nq["annual_multiple"] - 1) * 2.0 / 4.0)
    # junior tranches always use more headroom than senior ones
    for s in r["abf_structures"]:
        used = [t["used"] for t in s["tranches"]]
        assert used == sorted(used)


def test_severe_stress_reaches_principal_loss(kit):
    r = stress_response(kit, {"unrate_pp": 5.0, "sloos": 70.0})
    assert _structure(r, "card_trust")["tranches"][-1]["status"] == "loss"
    # student equation is unusable → its structure never moves
    assert all(t["used"] == 0.0 for t in _structure(r, "student_private")["tranches"])


def test_pdp_dscr_falls_with_unhedged_prices(kit):
    r = stress_response(kit, {"oil_pct": -40.0})
    pdp = _structure(r, "pdp")
    assert pdp["price_pct"] == pytest.approx(-40.0)
    assert pdp["cash_flow_pct"] == pytest.approx(0.25 * -40.0 / 0.65)
    bb = pdp["tranches"][-1]
    assert bb["stressed"] == pytest.approx(1.35 * (1 - 0.25 * 0.40 / 0.65))
    assert bb["status"] == "at risk"                      # below the 1.25× cash trap
    assert all("expected_structures" in c for c in kit["checks"])


# --- regime playbook ---------------------------------------------------------------------

def _marks():
    from macrobot.synthesis.abf_playbook import SpreadMark
    from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES

    return [SpreadMark(s.key, t.rating, 100.0 * (i + 1), "floating" if s.key == "auto_subprime"
                       else "fixed")
            for s in GENERIC_STRUCTURES for i, t in enumerate(s.tranches)]


def test_playbook_baseline_ranks_on_spread_alone(kit):
    from macrobot.synthesis.abf_playbook import build_playbook

    pb = build_playbook(kit, _marks())
    base = next(r for r in pb["regimes"] if r["name"] == "baseline")
    for s in base["structures"]:
        if not s["modelled"]:
            continue
        top = max(s["tranches"], key=lambda t: t["spread_bp"])
        assert s["pick"] == top["rating"]                  # nothing stressed → widest spread
        assert s["score"] == pytest.approx(top["spread_bp"] / pb["floor_used_pp"])
    scores = [s["score"] for s in base["structures"] if s["modelled"]]
    assert scores == sorted(scores, reverse=True)


def test_playbook_never_picks_an_at_risk_tranche(kit):
    from macrobot.synthesis.abf_playbook import build_playbook

    pb = build_playbook(kit, _marks())
    rec = next(r for r in pb["regimes"] if r["name"] == "recession")
    seen_avoid = False
    for s in rec["structures"]:
        by = {t["rating"]: t for t in s["tranches"]}
        seen_avoid |= any(t["avoid"] for t in s["tranches"])
        if s["pick"] is not None:
            assert not by[s["pick"]]["avoid"]
            used_pp = max(by[s["pick"]]["used"], 0.0) * 100.0
            assert s["score"] == pytest.approx(
                by[s["pick"]]["spread_bp"] / max(used_pp, pb["floor_used_pp"]))
    assert seen_avoid                                       # the recession does bite somewhere


def test_playbook_rate_flags(kit):
    from macrobot.synthesis.abf_playbook import build_playbook

    pb = build_playbook(kit, _marks())
    shock = next(r for r in pb["regimes"] if r["name"] == "rate_shock")
    by = {s["key"]: s for s in shock["structures"]}
    assert by["auto_prime"]["rate_mark_pct"] == pytest.approx(
        -by["auto_prime"]["wal_years"] * shock["d_10y_bp"] / 100.0)
    assert by["auto_prime"]["rate_mark_pct"] < 0            # fixed loses when the 10y rises
    assert by["auto_subprime"]["rate_mark_pct"] is None           # floating carries no price mark
    assert by["auto_subprime"]["coupon_change_bp"] == pytest.approx(shock["d_policy_bp"])


def test_spread_file_covers_every_generic_tranche():
    from macrobot.synthesis.abf_playbook import load_spreads
    from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES

    have = {(m.structure, m.rating) for m in load_spreads()}
    want = {(s.key, t.rating) for s in GENERIC_STRUCTURES for t in s.tranches}
    assert want <= have


def test_spread_file_rejects_bad_coupon(tmp_path):
    from macrobot.synthesis.abf_playbook import load_spreads

    p = tmp_path / "s.csv"
    p.write_text("# c\nstructure,rating,spread_bp,coupon\nbsl_clo,AAA,120,variable\n")
    with pytest.raises(ValueError):
        load_spreads(p)


def test_playbook_leaves_unmodelled_classes_unranked(kit):
    from macrobot.synthesis.abf_playbook import build_playbook

    kit["abf"]["classes"][0]["usable"] = False
    dead = kit["abf"]["classes"][0]["key"]
    pb = build_playbook(kit, _marks())
    spec = {s["key"]: s for s in kit["abf"]["structures"]["structures"]}
    for r in pb["regimes"]:
        hit = [s for s in r["structures"] if spec[s["key"]]["asset_class"] == dead]
        assert hit and all(s["pick"] is None and not s["modelled"] for s in hit)
        assert r["structures"][-1]["modelled"] is False     # sorted to the bottom


# --- consumer segments -------------------------------------------------------------------

def test_consumer_segments_follow_the_national_shock(kit):
    base = stress_response(kit)["consumer"]
    assert all(v["delta"] == 0.0 for v in base.values())
    res = stress_response(kit, {"unrate_pp": 2.0})
    c, d_u = res["consumer"], res["deltas"]["d_unrate_pp"]
    assert c["st_tx_u"]["delta"] == pytest.approx(0.9 * d_u)       # state cyclical beta
    assert c["st_ca_u"]["delta"] > c["st_tx_u"]["delta"]
    hpi = res["abf"]["hpi"]["delta"]                               # national home prices
    assert c["st_ca_hpi"]["delta"] == pytest.approx(1.5 * hpi)
    assert c["st_ca"]["delta"] == pytest.approx(0.6 * 1.3 * d_u - 0.04 * 1.5 * hpi)
    assert c["st_ca"]["stressed"] == pytest.approx(1.9 + c["st_ca"]["delta"])
    assert c["age_cc_4049"]["delta"] == pytest.approx(0.96 * d_u)
    assert c["age_cc_1829"]["delta"] == 0.0                        # unusable → no shock
    assert c["age_mortgage_4049"]["delta"] == pytest.approx(0.75 * d_u - 0.006 * hpi)


def test_regional_shock_hits_only_that_state(kit):
    nat = stress_response(kit, {"unrate_pp": 1.0})["consumer"]
    reg = stress_response(kit, {"unrate_pp": 1.0},
                          regional={"CA": {"unrate_pp": 2.0, "hpi_pct": -10.0}})["consumer"]
    assert reg["st_ca_u"]["delta"] == pytest.approx(nat["st_ca_u"]["delta"] + 2.0)
    assert reg["st_ca"]["delta"] == pytest.approx(
        nat["st_ca"]["delta"] + 0.6 * 2.0 + 0.04 * 10.0)
    for k in ("st_tx", "st_tx_u", "age_cc_4049", "age_mortgage_4049"):
        assert reg[k]["delta"] == pytest.approx(nat[k]["delta"])
    solo = stress_response(kit, regional={"TX": {"unrate_pp": 3.0}})
    assert solo["consumer"]["st_tx"]["delta"] == pytest.approx(0.9)
    assert solo["abf"]["cards"]["delta"] == 0.0                    # national views untouched


def test_consumer_checks_ship_with_the_kit(kit):
    for chk in kit["checks"]:
        ref = stress_response(kit, chk["inputs"])["consumer"]
        assert chk["expected_consumer"] == {k: pytest.approx(v["delta"])
                                            for k, v in ref.items()}
    assert {s["code"] for s in kit["consumer"]["states"]} >= {"TX", "CA"}


def test_consumer_block_describes_grids_and_state_measures(kit):
    c = kit["consumer"]
    assert [g["key"] for g in c["grids"]] == ["age", "score"]      # no income rows in fixture
    score = next(g for g in c["grids"] if g["key"] == "score")
    assert {col["key"] for col in score["cols"]} == {"prime", "nonprime"}
    tx = next(s for s in c["states"] if s["code"] == "TX")
    assert tx["measures"] == ["auto", "flow"] and tx["unrate"] == pytest.approx(4.4)
    assert {m["key"]: m["suffix"] for m in c["state_measures"]} == {"auto": "_auto", "flow": ""}
    assert c["mix"] == ["mix_subprime"]
    res = stress_response(kit, {"unrate_pp": 2.0})["consumer"]
    assert res["st_tx_auto"]["delta"] == pytest.approx(0.5 * 0.9 * 2.0)
    assert res["score_auto_nonprime"]["delta"] == pytest.approx(1.5)
    assert res["score_auto_prime"]["delta"] == 0.0
    assert res["mix_subprime"]["stressed"] == pytest.approx(15.8 + 0.52)


def test_metros_follow_national_unemployment_and_home_prices(kit):
    rows = {r["code"]: r for r in kit["consumer"]["metros"]["rows"]}
    assert set(rows) == {"M100", "M200"} and set(rows["M100"]["measures"]) == {"mort", "auto"}
    res = stress_response(kit, {"unrate_pp": 2.0, "hpi_pct": -10.0})
    d_u, hpi = res["deltas"]["d_unrate_pp"], res["abf"]["hpi"]["delta"]
    assert res["metros"]["M100"]["mort"] == pytest.approx(0.6 * d_u - 0.02 * hpi)
    assert res["metros"]["M100"]["auto"] == pytest.approx(0.3 * d_u)
    assert res["metros"]["M200"]["auto"] == 0.0                    # unusable → no shock
    assert all(v == 0.0 for m in stress_response(kit)["metros"].values() for v in m.values())
    assert "M100:mort" in kit["checks"][0]["expected_metros"]


def test_consumer_watch_block(tmp_path):
    from macrobot.reporting.tcred import consumer_watch_block

    s = ForecastStore(tmp_path / "w.parquet")
    assert consumer_watch_block(s) is None
    rows = [("ew_card_dpd30_level", 0, 3.0), ("ew_card_dpd30_z", 0, 0.7),
            ("ew_card_dpd30_chg4q", 0, -0.1), ("ew_card_dpd30_lead", 0, 4.0),
            ("ew_card_dpd30_corr", 0, 0.55), ("ew_card_dpd30_incr_r2", 0, 0.48),
            ("ew_card_dpd30_n", 0, 41.0), ("ew_card_dpd30_leading", 0, 1.0),
            ("ew_card_dpd30_implied", 0, 0.17), ("ew_card_dpd30_coef", 0, 0.9),
            ("ew_card_dpd30_hist", 0, 3.0), ("ew_card_dpd30_hist", -1, 3.3),
            ("ew_card_dpd30_hist", -2, 3.4), ("ew_composite_z", 0, 1.2),
            ("ew_implied_median", 0, 0.17), ("ew_target_level", 0, 3.8),
            ("ew_target_chg4q", 0, -0.4), ("ew_seg_DELINQ_AGE_U40_level", 0, 17.0),
            ("ew_seg_DELINQ_AGE_U40_z", 0, 0.1), ("ew_seg_DELINQ_AGE_U40_chg12", 0, -1.6)]
    s.append(_fc("consumer_early_warning", rows))
    b = json.loads(json.dumps(consumer_watch_block(s)))
    ind = b["indicators"][0]
    assert ind["key"] == "card_dpd30" and ind["leading"] and ind["lead_q"] == 4
    assert ind["history"] == [3.4, 3.3, 3.0]                       # oldest → newest
    assert b["composite_z"] == 1.2 and b["target"]["level"] == 3.8
    assert b["segments"]["cells"]["DELINQ_AGE_U40"]["chg12"] == -1.6


def test_desk_deal_flows_into_kit_and_playbook(tmp_path, monkeypatch):
    """A deal in the private desk files reaches the stress kit and gets ranked."""
    from macrobot.config import SETTINGS
    from macrobot.synthesis.abf_playbook import build_playbook, load_spreads

    d = SETTINGS.desk_private_dir                    # empty temp dir (conftest)
    (d / "abf_deals.csv").write_text(
        "deal_key,label,asset_class,kind,rating,multiple,base_loss_pct,wal_years\n"
        "desk_auto_1,Desk auto 1,auto,loss_multiple,AAA,5.0,1.0,2.0\n"
        "desk_auto_1,Desk auto 1,auto,loss_multiple,BBB,2.0,1.0,2.0\n")
    (d / "abf_spreads.csv").write_text(
        "structure,rating,spread_bp,coupon,as_of,source\n"
        "desk_auto_1,AAA,55,fixed,2026-12-16,desk\n"
        "desk_auto_1,BBB,140,fixed,2026-12-16,desk\n")
    monkeypatch.setattr("macrobot.reporting.tcred.soft_data_block", lambda *a, **k: None)
    payload = json.loads(json.dumps(tcred_views_payload(_store(tmp_path))))
    keys = [s["key"] for s in payload["stress_kit"]["abf"]["structures"]["structures"]]
    assert "desk_auto_1" in keys
    pb = build_playbook(payload["stress_kit"], load_spreads())
    row = next(s for s in pb["regimes"][0]["structures"] if s["key"] == "desk_auto_1")
    assert {t["source"] for t in row["tranches"]} == {"desk"}
    assert not pb["all_generic"]
    assert payload["abf_playbook"]["regimes"][0]["structures"]
