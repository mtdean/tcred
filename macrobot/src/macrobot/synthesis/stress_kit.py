"""Interactive stress kit: everything a client needs to re-run the credit views
under a user-chosen macro shock, without calling back into macrobot.

`build_stress_kit` packs the baseline paths, the transmission assumptions, the
satellite elasticities, the fair-value sensitivities, the total-return pieces
and the stance thresholds into one plain-JSON dict. `stress_response(kit,
inputs)` is the *reference implementation* of the what-if on that dict alone —
the dashboard's TypeScript engine mirrors it line for line. To keep the two
honest, the kit carries `checks`: the shipped scenario library evaluated by the
authoritative path (`views.scenario_impact`); the client re-computes them and
flags any mismatch. `tests/test_stress_kit.py` asserts the same equality here.

Inputs (all deltas over the next 12 months unless noted):
    core_pce_pp, unrate_pp, vix, sloos, term_premium_bp, policy_bp  — MacroShock
    vol_mult (rates vol ×), funding_z (shift)                       — extra overlays on
                                                                       top of what VIX implies;
                                                                       the totals feed spreads
    ebitda_pct                                                       — extra borrower EBITDA
                                                                       shock on top of what
                                                                       unemployment implies
                                                                       (coverage chart only)
    hpi_pct, car_pct, oil_pct, cre_price_pct                         — extra home-price,
                                                                       used-car, oil & gas and
                                                                       CRE price moves on top of
                                                                       what unemployment implies
    real_wage_pct                                                    — extra real-wage change on
                                                                       top of the inflation-implied
                                                                       one (linked models)

Linked models (`kit["linked"]`, `synthesis.scenario_link`): consumer
delinquency by product, discretionary / essential spending, the unemployment
path, bank CRE delinquency and interest coverage by firm size, computed by
`scenario_link.linked_response` on the same drivers the scenario library uses,
so a slider setting equal to a preset gives that preset's Scenario Chain row.

ABF collateral (`kit["abf"]`, from the `abf_collateral` model): per asset class,
the 12-month change in its loss / delinquency rate, and per collateral-value
driver its % change. Drivers are evaluated first so loss equations see the
total price move; equations marked not usable apply no shock. Generic deal
structures (`synthesis.abf_structures`) then turn those into tranche cushion.
Path timing: market variables (rates, spreads, EBITDA) reach their full move
after `phase_months` and hold; loss rates move linearly to their 4-quarter
change at month 12 (the satellites are 4q-change regressions).

Uncertainty bands: the spread fans keep their baseline *proportional* width
around the shifted median (the spread forecast is a distribution of log
changes, so wider spreads carry wider bands); the 10-year band is ±1σ of
rates vol, σ(h) = rates vol × √(h/12), scaled by the scenario's vol multiple.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import asdict
from typing import Any

import numpy as np

from macrobot.forecasts.store import ForecastStore
from macrobot.synthesis.abf_structures import structure_response, structures_block
from macrobot.synthesis.scenario_link import flatten_linked, linked_block, linked_response
from macrobot.synthesis.transmission import TransmissionConfig, _satellites

HORIZON_M = 12
CHECK_METROS = 12          # metros whose answers ship in the kit's engine checks

INPUT_SPEC: list[dict[str, Any]] = [
    {"key": "core_pce_pp", "label": "Core inflation surprise", "unit": "pp",
     "min": -2.0, "max": 4.0, "step": 0.25, "default": 0.0},
    {"key": "unrate_pp", "label": "Unemployment shock", "unit": "pp",
     "min": -1.0, "max": 5.0, "step": 0.25, "default": 0.0},
    {"key": "vix", "label": "VIX change", "unit": "pts",
     "min": -10.0, "max": 50.0, "step": 1.0, "default": 0.0},
    {"key": "sloos", "label": "Banks tightening (net %)", "unit": "pts",
     "min": -20.0, "max": 70.0, "step": 5.0, "default": 0.0},
    {"key": "term_premium_bp", "label": "Term-premium shock (10y)", "unit": "bp",
     "min": -100.0, "max": 250.0, "step": 10.0, "default": 0.0},
    {"key": "policy_bp", "label": "Fed move beyond its reaction", "unit": "bp",
     "min": -300.0, "max": 300.0, "step": 25.0, "default": 0.0},
    {"key": "vol_mult", "label": "Extra rates volatility", "unit": "×",
     "min": 0.5, "max": 2.5, "step": 0.1, "default": 1.0},
    {"key": "funding_z", "label": "Extra funding stress", "unit": "σ",
     "min": -1.0, "max": 4.0, "step": 0.25, "default": 0.0},
    {"key": "ebitda_pct", "label": "Extra borrower EBITDA", "unit": "%",
     "min": -30.0, "max": 10.0, "step": 1.0, "default": 0.0},
    {"key": "hpi_pct", "label": "Extra home prices", "unit": "%",
     "min": -30.0, "max": 15.0, "step": 1.0, "default": 0.0},
    {"key": "car_pct", "label": "Extra used-car prices", "unit": "%",
     "min": -30.0, "max": 30.0, "step": 1.0, "default": 0.0},
    {"key": "oil_pct", "label": "Extra oil & gas prices", "unit": "%",
     "min": -60.0, "max": 60.0, "step": 5.0, "default": 0.0},
    {"key": "cre_price_pct", "label": "Extra CRE prices", "unit": "%",
     "min": -40.0, "max": 20.0, "step": 1.0, "default": 0.0},
    {"key": "real_wage_pct", "label": "Extra real-wage change", "unit": "%",
     "min": -8.0, "max": 4.0, "step": 0.5, "default": 0.0},
]
# input → the abf driver targets it adds to
ABF_OVERLAYS: dict[str, tuple[str, ...]] = {
    "hpi_pct": ("p_hpi",), "car_pct": ("p_car",), "oil_pct": ("p_oil", "p_gas"),
    "cre_price_pct": ("p_cre",),
}


def default_inputs() -> dict[str, float]:
    return {spec["key"]: float(spec["default"]) for spec in INPUT_SPEC}


# --- reference what-if on the kit ------------------------------------------------------

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _run_classes(classes: list[dict], reg: dict[str, float],
                 extra: dict[str, float]) -> dict[str, dict[str, float | None]]:
    """Evaluate satellite equations, drivers first: a driver's total move
    (equation + `extra` overlay) is written into `reg` so later equations see
    it; equations marked not usable apply no shock."""
    out: dict[str, dict[str, float | None]] = {}
    for c in sorted(classes, key=lambda c: c["kind"] != "driver"):
        d = (sum(b * reg.get(r, 0.0) for r, b in c["coefs"].items())
             if c["usable"] else 0.0)
        if c["kind"] == "driver":
            d += extra.get(c["target"], 0.0)
            reg[c["target"]] = d
            out[c["key"]] = {"delta": d, "stressed": None}
        else:
            lvl = c.get("level")
            out[c["key"]] = {"delta": d,
                             "stressed": None if lvl is None else max(lvl + d, 0.0)}
    return out


def stress_response(kit: dict, inputs: dict[str, float] | None = None, *,
                    phase_months: int = 6,
                    regional: dict[str, dict[str, float]] | None = None) -> dict:
    """The credit views under `inputs` (missing keys = defaults), from the kit alone.

    `regional` adds a local shock on top of what the national scenario implies:
    `{"TX": {"unrate_pp": 2.0, "hpi_pct": -10.0}}` (consumer segments only)."""
    x = {**default_inputs(), **(inputs or {})}
    pol, sat, fv = kit["policy"], kit["satellites"], kit["fair_value"]

    # 1) policy reaction and curve
    d_policy = x["policy_bp"] + pol["policy_per_core_pp"] * x["core_pce_pp"] * 100.0
    d_2y = pol["two_year_passthrough"] * d_policy
    d_10y = pol["ten_year_passthrough"] * d_policy + x["term_premium_bp"]
    d_slope = d_10y - d_2y
    d_u = x["unrate_pp"] + pol["unrate_per_100bp"] * d_policy / 100.0

    # 2) volatility and funding respond to the risk shock; sliders add on top
    vol_mult = x["vol_mult"] * math.exp(sat.get("rates_vol_d_vix", 0.0) * x["vix"])
    d_funding = x["funding_z"] + sat.get("funding_d_vix", 0.0) * x["vix"]

    # 2b) spreads and losses (satellites)
    d_baa = (sat["spread_d_vix"] * x["vix"] + sat["spread_d_u"] * d_u
             + sat["spread_d_slope"] * d_slope / 100.0
             + sat.get("spread_d_log_rvol", 0.0) * math.log(vol_mult)
             + sat.get("spread_d_funding_z", 0.0) * d_funding)
    d_hy = sat["hy_per_baa"] * d_baa
    d_ig = sat["ig_per_baa"] * d_baa
    d_corp = (sat["corp_loss_d_u"] * d_u + sat["corp_loss_d_baa"] * d_baa
              + sat.get("corp_loss_sloos_ci", 0.0) * x["sloos"])
    d_card = sat["consumer_loss_d_u"] * d_u + sat["consumer_loss_sloos_card"] * x["sloos"]

    d_ebitda = x["ebitda_pct"] + sat.get("ebitda_d_u", 0.0) * d_u

    # 3) fair value moves too — only widening beyond it reads as cheap
    d_fv_log = (fv["coef_logvix"] * math.log(max(fv["vix_now"] + x["vix"], 1.0) / fv["vix_now"])
                + fv["coef_slope"] * d_slope / 100.0 + fv["coef_rate"] * d_10y / 100.0)
    # … and so does spread that pays for higher expected losses (unemployment)
    d_hy_fv = (fv["hy_fair_value"] * (math.exp(d_fv_log) - 1.0)
               + sat["hy_per_baa"] * sat["spread_d_u"] * d_u)

    # 4) stance votes
    ev, th = kit["stance"]["evidence"], kit["stance"]["thresholds"]
    votes: list[int] = []
    labels = {"valuation": "unknown", "loss_cycle": "unknown",
              "volatility": "unknown", "funding": "unknown"}
    if ev.get("hy_gap_pp") is not None:
        gap = ev["hy_gap_pp"] + d_hy - d_hy_fv
        labels["valuation"], v = (("cheap", -1) if gap > th["gap_cheap_above_pp"] else
                                  ("rich", 1) if gap < th["gap_rich_below_pp"] else ("fair", 0))
        votes.append(v)
    if ev.get("loss_chg_pp") is not None:
        chg = ev["loss_chg_pp"] + d_corp
        labels["loss_cycle"], v = (
            ("deteriorating", 1) if chg > th["loss_deteriorating_above_pp"] else
            ("improving", -1) if chg < th["loss_improving_below_pp"] else ("stable", 0))
        votes.append(v)
    if ev.get("rates_vol_bp") is not None and ev.get("rates_vol_uncond_bp"):
        ratio = ev["rates_vol_bp"] * vol_mult / ev["rates_vol_uncond_bp"]
        labels["volatility"], v = (
            ("elevated", 1) if ratio > th["vol_elevated_above_ratio"] else
            ("low", -1) if ratio < th["vol_low_below_ratio"] else ("normal", 0))
        votes.append(v)
    if ev.get("funding_z") is not None:
        z = ev["funding_z"] + d_funding
        labels["funding"], v = (
            ("stressed", 1) if z >= th["funding_stressed_at_z"] else
            ("elevated", 1) if z >= th["funding_elevated_at_z"] else
            ("normal", 0) if z >= th["funding_normal_at_z"] else ("calm", -1))
        votes.append(v)
    score = float(sum(votes))
    stance = ("unknown" if not votes else
              "risk_off" if score >= th["risk_off_at_score"] else
              "risk_on" if score <= th["risk_on_at_score"] else "neutral")

    # 5) 12m total return
    tr: dict[str, dict[str, float]] = {}
    base_loss = kit["total_return"]["base_loss_pp"]
    for tag, d_spread in (("hy", d_hy), ("ig", d_ig)):
        t = kit["total_return"]["indices"].get(tag)
        if t is None:
            continue
        rate_pnl = -t["duration"] * (t["d_rate_base_pp"] + d_10y / 100.0)
        spread_pnl = -t["duration"] * (t["d_spread_base_pp"] + d_spread)
        loss = (base_loss + d_corp) * t["loss_mult"]
        tr[tag] = {"total_return": t["carry"] + rate_pnl + spread_pnl - loss,
                   "carry": t["carry"], "rate_pnl": rate_pnl, "spread_pnl": spread_pnl,
                   "expected_loss": loss}

    # 6) paths
    P = kit["paths"]

    def market(h: int) -> float:              # share of a market move in place at month h
        return min(h / phase_months, 1.0) if phase_months > 0 else 1.0

    def shifted(
        base: list[float] | None, delta: float, weight: Callable[[int], float],
    ) -> list[float] | None:
        return None if base is None else [b + delta * weight(h) for h, b in zip(P["h"], base,
                                                                                 strict=True)]

    def loss_w(h: int) -> float:
        return min(h / HORIZON_M, 1.0)

    paths: dict[str, Any] = {
        "h": P["h"],
        "policy": shifted(P.get("policy"), d_policy / 100.0, market),
        "ust10": shifted(P.get("ust10"), d_10y / 100.0, market),
        "corp_loss": shifted(P.get("corp_loss"), d_corp, loss_w),
        "card_loss": shifted(P.get("card_loss"), d_card, loss_w),
    }
    for tag, d_spread in (("hy", d_hy), ("ig", d_ig)):
        fan = P.get(tag)
        if fan is None:
            paths[tag] = None
            continue
        med = [max(v, 0.0) for v in shifted(fan["median"], d_spread, market)]  # type: ignore[union-attr]
        paths[tag] = {"median": med, **{
            k: [m * (q / b) if b > 0 else m
                for m, q, b in zip(med, fan[k], fan["median"], strict=True)]
            for k in ("p16", "p84")}}
    rv = kit["stance"]["evidence"].get("rates_vol_bp")
    if paths["ust10"] is not None and rv is not None:
        sd = [rv / 100.0 * math.sqrt(h / HORIZON_M) * (1.0 + (vol_mult - 1.0) * market(h))
              for h in P["h"]]
        paths["ust10_band"] = {
            "lo": [v - s for v, s in zip(paths["ust10"], sd, strict=True)],
            "hi": [v + s for v, s in zip(paths["ust10"], sd, strict=True)]}
    fl = kit.get("floating")
    if fl is not None and P.get("sofr") is not None:
        sofr = shifted(P["sofr"], d_policy / 100.0, market)
        assert sofr is not None
        coupon = [max(s, fl["sofr_floor_pct"]) + fl["spread_pct"] for s in sofr]
        share = []
        for h, c in zip(P["h"], coupon, strict=True):
            ebitda = ((1.0 + fl["ebitda_growth_pct"] / 100.0) ** (h / 12.0)
                      * max(1.0 + d_ebitda / 100.0 * market(h), 0.05))
            zc = (math.log(ebitda / (c / 100.0)) - math.log(fl["leverage_median"])) \
                / fl["leverage_log_sd"]
            share.append(1.0 - _norm_cdf(zc))
        paths.update({"sofr": sofr, "coupon": coupon, "share_icr_lt_1": share})

    # 7) ABF collateral: drivers first, then losses on the total driver moves
    abf_out: dict[str, dict[str, float | None]] = {}
    abf = kit.get("abf")
    reg = {"d_u": d_u, "d_vix": x["vix"], "sloos_card": x["sloos"], "sloos_ci": x["sloos"]}
    if abf:
        extra: dict[str, float] = {}
        for key, targets in ABF_OVERLAYS.items():
            for t in targets:
                extra[t] = extra.get(t, 0.0) + x[key]
        abf_out = _run_classes(abf["classes"], reg, extra)

    # 8) consumer segments: same equations by age band and state; they read the
    #    national home-price and used-car moves left in `reg` by the ABF drivers
    consumer_out: dict[str, dict[str, float | None]] = {}
    consumer = kit.get("consumer")
    if consumer:
        local: dict[str, float] = {}
        for code, shock in (regional or {}).items():
            lc = code.lower()
            local[f"u_{lc}"] = float(shock.get("unrate_pp", 0.0))
            local[f"h_{lc}"] = float(shock.get("hpi_pct", 0.0))
        consumer_out = _run_classes(consumer["classes"], reg, local)
    # metro areas: reduced-form betas to the national unemployment and home-price moves
    metro_out: dict[str, dict[str, float]] = {}
    for row in ((consumer or {}).get("metros") or {}).get("rows", []):
        metro_out[row["code"]] = {
            m: (v["b_u"] * d_u + v["b_hpi"] * reg.get("p_hpi", 0.0)) if v["usable"] else 0.0
            for m, v in row["measures"].items()}

    abf_structures = (structure_response(abf["structures"], abf["classes"], abf_out)
                      if abf and abf.get("structures") else [])

    # 9) linked models (synthesis.scenario_link): the same drivers the scenario
    #    library uses — collateral prices are the ABF driver moves left in `reg`
    linked = None
    if kit.get("linked"):
        linked = linked_response(kit["linked"], {
            "unrate_pp": d_u, "sloos": x["sloos"], "ebitda_pct": d_ebitda,
            "tbill_pp": pol["tbill_per_policy"] * d_policy / 100.0,
            "real_wage_pct": pol["real_wage_per_core_pp"] * x["core_pce_pp"]
            + x["real_wage_pct"],
            "home_price_pct": reg.get("p_hpi", x["hpi_pct"]),
            "used_car_pct": reg.get("p_car", x["car_pct"]),
            "cre_price_pct": reg.get("p_cre", x["cre_price_pct"])})

    return {
        "abf": abf_out,
        "abf_structures": abf_structures,
        "consumer": consumer_out,
        "metros": metro_out,
        "linked": linked,
        "deltas": {"d_policy_bp": d_policy, "d_2y_bp": d_2y, "d_10y_bp": d_10y,
                   "d_slope_bp": d_slope, "d_unrate_pp": d_u, "d_baa_pp": d_baa,
                   "d_hy_oas_pp": d_hy, "d_ig_oas_pp": d_ig, "d_corp_loss_pp": d_corp,
                   "d_card_loss_pp": d_card, "d_hy_fair_value_pp": d_hy_fv,
                   "vol_mult": vol_mult, "d_funding_z": d_funding,
                   "d_ebitda_pct": d_ebitda},
        "stance": {"stance": stance, "score": score, **labels},
        "total_return": tr,
        "paths": paths,
    }


# --- builder -----------------------------------------------------------------------------

def _monthly(points: list[tuple[int, float | None]]) -> list[float] | None:
    """Interpolate (month, value) points onto the monthly 0..HORIZON_M grid."""
    pts = [(m, v) for m, v in points if v is not None and np.isfinite(v)]
    if len(pts) < 2 or pts[0][0] != 0 or pts[-1][0] < HORIZON_M:
        return None
    xs, ys = zip(*pts, strict=True)
    return [float(v) for v in np.interp(range(HORIZON_M + 1), xs, ys)]


def build_stress_kit(store: ForecastStore, payload: dict, *,
                     transmission: TransmissionConfig | None = None) -> dict | None:
    """Assemble the kit from the views `payload` (the TCRED bundle being built)
    and the store. None when the pieces a what-if needs are missing."""
    from macrobot.synthesis.views import (
        SCENARIO_LIBRARY,
        STANCE_THRESHOLDS,
        TotalReturnConfig,
        scenario_impact,
    )

    sat = _satellites(store)
    need = ("spread_d_vix", "spread_d_u", "spread_d_slope", "corp_loss_d_u",
            "corp_loss_d_baa", "consumer_loss_d_u", "consumer_loss_sloos_card")
    cs = store.latest("credit_spread")
    if any(k not in sat for k in need) or cs.empty:
        return None
    r = cs.drop_duplicates("variable", keep="last").set_index("variable")["point"]
    fv_need = ("fv_coef_logvix", "fv_coef_slope", "fv_coef_rate", "fv_vix_now",
               "hy_oas_fairvalue")
    tr_payload = (payload.get("credit_total_return") or {}).get("indices") or {}
    if any(k not in r for k in fv_need) or not tr_payload:
        return None

    tr_cfg = TotalReturnConfig()
    mults = {"hy": tr_cfg.hy_loss_multiplier, "ig": tr_cfg.ig_loss_multiplier}
    indices, base_loss = {}, 0.0
    for tag, d in tr_payload.items():
        if d.get("carry") is None:
            continue
        indices[tag] = {"carry": d["carry"], "duration": d["duration"],
                        "d_rate_base_pp": d["d_rate_bp"] / 100.0,
                        "d_spread_base_pp": d["d_spread_bp"] / 100.0,
                        "loss_mult": mults[tag]}
        if tag == "hy" and mults["hy"]:
            base_loss = d["expected_loss"] / mults["hy"]

    ev = (payload.get("credit_view") or {}).get("evidence") or {}
    concepts = {c["key"]: c for c in payload.get("concepts", [])}

    def concept_path(key: str) -> list[float] | None:
        c = concepts.get(key)
        return None if c is None else _monthly([(p["h_m"], p["ensemble"]) for p in c["path"]])

    def block_path(block: dict | None, field: str) -> list[float] | None:
        return None if not block else _monthly([(p["h"], p.get(field)) for p in block["path"]])

    so = (payload.get("spread_outlook") or {}).get("indices") or {}

    def fan(tag: str) -> dict[str, list[float]] | None:
        idx = so.get(tag)
        if idx is None:
            return None
        out = {}
        for k in ("median", "p16", "p84"):
            path = _monthly([(p["h"], p[k] if p[k] is not None else p["median"])
                             for p in idx["path"]])
            if path is None:
                return None
            out[k] = path
        return out

    floating = payload.get("floating_rate") or {}
    fl_cfg = floating.get("config") or {}
    fl_keys = ("spread_pct", "sofr_floor_pct", "leverage_median", "leverage_log_sd",
               "ebitda_growth_pct")
    kit: dict[str, Any] = {
        "version": 2,
        "inputs": INPUT_SPEC,
        "policy": asdict(transmission or TransmissionConfig()),
        "satellites": {**{k: sat[k] for k in need},
                       "hy_per_baa": sat.get("hy_per_baa", 4.0),
                       "ig_per_baa": sat.get("ig_per_baa", 1.0),
                       "rates_vol_d_vix": sat.get("rates_vol_d_vix", 0.0),
                       "funding_d_vix": sat.get("funding_d_vix", 0.0),
                       "spread_d_log_rvol": sat.get("spread_d_log_rvol", 0.0),
                       "spread_d_funding_z": sat.get("spread_d_funding_z", 0.0),
                       "corp_loss_sloos_ci": sat.get("corp_loss_sloos_ci", 0.0),
                       "ebitda_d_u": sat.get("ebitda_d_u", 0.0)},
        "fair_value": {"coef_logvix": float(r["fv_coef_logvix"]),
                       "coef_slope": float(r["fv_coef_slope"]),
                       "coef_rate": float(r["fv_coef_rate"]),
                       "vix_now": float(r["fv_vix_now"]),
                       "hy_fair_value": float(r["hy_oas_fairvalue"])},
        "stance": {
            "evidence": {"hy_gap_pp": ev.get("hy_oas_fairvalue_gap_pct"),
                         "loss_chg_pp": ev.get("default_rate_4q_change_pct"),
                         "rates_vol_bp": ev.get("rates_vol_bp"),
                         "rates_vol_uncond_bp": ev.get("rates_vol_uncond_bp"),
                         "funding_z": ev.get("funding_stress_z")},
            "thresholds": dict(STANCE_THRESHOLDS),
        },
        "total_return": {"base_loss_pp": base_loss, "indices": indices},
        "paths": {
            "h": list(range(HORIZON_M + 1)),
            "policy": block_path(payload.get("policy_path"), "point"),
            "ust10": concept_path("ust_10y"),
            "hy": fan("hy"), "ig": fan("ig"),
            "corp_loss": concept_path("default_rate"),
            "card_loss": concept_path("consumer_loss_rate"),
            "sofr": block_path(floating, "base_rate"),
        },
        "floating": ({k: fl_cfg[k] for k in fl_keys}
                     if all(k in fl_cfg for k in fl_keys) else None),
    }

    # Presets = the scenario library; checks = the authoritative engine's answers.
    presets: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    for sc in SCENARIO_LIBRARY:
        if sc.rate_bp or sc.spread_bp or sc.loss_pp:
            continue                                  # desk-unit overlays aren't kit inputs
        m = sc.macro
        inputs = {**default_inputs(),
                  **({} if m is None else
                     {"core_pce_pp": m.core_pce_pp, "unrate_pp": m.unrate_pp, "vix": m.vix,
                      "sloos": m.sloos, "term_premium_bp": m.term_premium_bp,
                      "policy_bp": m.policy_bp}),
                  "vol_mult": sc.vol_mult, "funding_z": sc.funding_z,
                  "ebitda_pct": sc.ebitda_pct, "hpi_pct": sc.hpi_pct, "car_pct": sc.car_pct,
                  "cre_price_pct": sc.cre_price_pct, "real_wage_pct": sc.real_wage_pct}
        presets.append({"name": sc.name, "label": sc.label, "inputs": inputs})
        si = scenario_impact(store, sc, tr_config=tr_cfg, transmission_config=transmission)
        checks.append({
            "name": sc.name, "inputs": inputs,
            "expected": {"stance": si.stance.stance, "score": si.stance.score,
                         **{f"{tag}_total_return": d["total_return"]
                            for tag, d in si.total_return.indices.items()}},
        })
    kit["presets"], kit["checks"] = presets, checks
    kit["abf"] = _abf_block(store)
    block = linked_block(store)
    kit["linked"] = block if any(v is not None for v in block.values()) else None
    kit["consumer"] = _consumer_block(store)
    if kit["consumer"]:
        for chk in checks:
            ref = stress_response(kit, chk["inputs"])
            chk["expected_consumer"] = {k: v["delta"] for k, v in ref["consumer"].items()}
            chk["expected_metros"] = {
                f"{code}:{m}": d for code, ms in list(ref["metros"].items())[:CHECK_METROS]
                for m, d in ms.items()}
    if kit["linked"]:
        # Linked-model answers: the reference engine's own, for the client mirror.
        for chk in checks:
            chk["expected_linked"] = flatten_linked(
                stress_response(kit, chk["inputs"])["linked"])
    if kit["abf"]:
        # ABF answers have no second engine; ship the reference's own so the
        # client mirror is still checked.
        for chk in checks:
            ref = stress_response(kit, chk["inputs"])
            chk["expected_abf"] = {k: v["delta"] for k, v in ref["abf"].items()}
            chk["expected_structures"] = {
                f"{s['key']}:{t['rating']}": t["stressed"]
                for s in ref["abf_structures"] for t in s["tranches"]}
    return kit


def _class_rows(store: ForecastStore, model_id: str, prefix: str,
                specs: tuple) -> list[dict]:
    """Fitted satellite equations of `model_id` as plain dicts (kit form)."""
    df = store.latest(model_id)
    if df.empty:
        return []
    r = df.drop_duplicates("variable", keep="last").set_index("variable")["point"]
    rows = []
    for spec in specs:
        pre = f"{prefix}_{spec.key}_"
        if f"{pre}r2" not in r or any(f"{pre}{reg}" not in r for reg in spec.regressors):
            continue
        level = float(r.get(f"{pre}level", float("nan")))
        mean = float(r.get(f"{pre}mean", float("nan")))
        rows.append({
            "key": spec.key, "label": spec.label, "kind": spec.kind, "target": spec.target,
            "measure": spec.measure, "source": spec.source, "relevance": spec.relevance,
            "coefs": {reg: float(r[f"{pre}{reg}"]) for reg in spec.regressors},
            "tstats": {reg: float(r[f"{pre}t_{reg}"]) for reg in spec.regressors
                       if f"{pre}t_{reg}" in r},
            "r2": float(r[f"{pre}r2"]), "n": int(r.get(f"{pre}n", 0)),
            "usable": bool(r.get(f"{pre}usable", 1.0) >= 0.5),
            "level": level if spec.kind == "loss" and np.isfinite(level) else None,
            "mean": mean if spec.kind == "loss" and np.isfinite(mean) else None,
        })
    return rows


def _abf_block(store: ForecastStore) -> dict | None:
    """Asset-class satellites from the latest `abf_collateral` run."""
    from macrobot.models.credit.abf_collateral import ABFCollateralConfig

    cfg = ABFCollateralConfig()
    classes = _class_rows(store, "abf_collateral", "abf", cfg.classes)
    if not classes:
        return None
    return {"classes": classes, "structures": structures_block(),
            "not_modelled": [{"label": a, "reason": b} for a, b in cfg.not_modelled]}


def _consumer_block(store: ForecastStore) -> dict | None:
    """Age, score, income and state satellites from the latest `consumer_segments` run."""
    from macrobot.models.credit.consumer_segments import (
        AGE_BANDS,
        AGE_PRODUCTS,
        CCE_PRODUCTS,
        INCOME_BANDS,
        SCORE_BANDS,
        STATE_MEASURES,
        STATES,
        ConsumerSegmentConfig,
    )

    cfg = ConsumerSegmentConfig()
    classes = _class_rows(store, "consumer_segments", "seg", cfg.classes)
    if not classes:
        return None
    have = {c["key"] for c in classes}
    # current level of each state's unemployment rate (drivers carry no level)
    df = store.latest("consumer_segments")
    r = df.drop_duplicates("variable", keep="last").set_index("variable")["point"]

    def opts(pairs: Iterable[tuple[str, str]]) -> list[dict]:
        return [{"key": k, "label": lab} for k, lab in pairs]

    flow = "flow of balances into 90+ days late (NY Fed)"
    stock = "share of borrowers with severely delinquent debt (Philadelphia Fed)"
    cce_rows = opts((k, v[0]) for k, v in CCE_PRODUCTS.items())
    grids: list[dict[str, Any]] = [
        {"key": "age", "title": "By borrower age", "measure": flow, "prefix": "age",
         "rows": opts((k.lower(), v[0]) for k, v in AGE_PRODUCTS.items()),
         "cols": opts((k.lower(), f"Age {lab}") for k, lab in AGE_BANDS), "note": ""},
        {"key": "score", "title": "By credit score", "measure": stock, "prefix": "score",
         "rows": cce_rows, "cols": opts((k, v[0]) for k, v in SCORE_BANDS.items()),
         "note": "A score already reflects delinquency, so the prime band hardly moves; "
                 "the cycle shows up in nonprime performance and in migration to subprime."},
        {"key": "inc", "title": "By neighbourhood income", "measure": stock, "prefix": "inc",
         "rows": cce_rows, "cols": opts((k, v[0]) for k, v in INCOME_BANDS.items()),
         "note": "Census-tract income, not the borrower's. History starts in 2014 and has "
                 "no recession outside the excluded pandemic quarters: weak evidence."},
    ]
    grids = [g for g in grids
             if any(f"{g['prefix']}_{row['key']}_{col['key']}" in have
                    for row in g["rows"] for col in g["cols"])]
    suffix = {m: "" if m == "flow" else f"_{m}" for m in STATE_MEASURES}
    states: list[dict[str, Any]] = []
    for code, name in STATES.items():
        lc = code.lower()
        measures = [m for m in STATE_MEASURES if f"st_{lc}{suffix[m]}" in have]
        if measures:
            states.append({"code": code, "name": name, "measures": measures,
                           "unrate": (float(r[f"seg_st_{lc}_u_level"])
                                      if f"seg_st_{lc}_u_level" in r else None)})
    return {
        "classes": classes,
        "metros": _metro_block(store),
        "grids": grids,
        "mix": [k for k in ("mix_subprime",) if k in have],
        "state_measures": [{"key": m, "label": v[0], "measure": v[1], "suffix": suffix[m]}
                           for m, v in STATE_MEASURES.items()
                           if any(m in st["measures"] for st in states)],
        "states": states,
        "regional_inputs": [
            {"key": "unrate_pp", "label": "Extra state unemployment", "unit": "pp",
             "min": -1.0, "max": 6.0, "step": 0.25, "default": 0.0},
            {"key": "hpi_pct", "label": "Extra state home prices", "unit": "%",
             "min": -30.0, "max": 15.0, "step": 1.0, "default": 0.0}],
        "not_modelled": [{"label": a, "reason": b} for a, b in cfg.not_modelled],
    }


def _metro_block(store: ForecastStore) -> dict | None:
    """Metro mortgage / auto betas from the latest `consumer_metros` run, in a
    compact form (one row per metro) — there are several hundred of them."""
    import re

    from macrobot.data.phil_cce import PhilFedCCESource
    from macrobot.models.credit.consumer_segments import METRO_MEASURES

    df = store.latest("consumer_metros")
    if df.empty:
        return None
    r = df.drop_duplicates("variable", keep="last").set_index("variable")["point"]
    try:
        names = PhilFedCCESource().cached_names()
    except Exception:
        names = {}
    codes = sorted({m.group(1) for v in r.index
                    if (m := re.match(r"metro_(m\d+)_[a-z]+_r2$", v))})
    rows = []
    for code in codes:
        measures = {}
        for mkey in METRO_MEASURES:
            pre = f"metro_{code}_{mkey}_"
            if f"{pre}r2" not in r or f"{pre}d_u" not in r:
                continue
            level = float(r.get(f"{pre}level", float("nan")))
            if not np.isfinite(level):
                continue
            measures[mkey] = {"level": level, "b_u": float(r[f"{pre}d_u"]),
                              "b_hpi": float(r.get(f"{pre}p_hpi", 0.0)),
                              "r2": float(r[f"{pre}r2"]),
                              "usable": bool(r.get(f"{pre}usable", 1.0) >= 0.5)}
        if measures:
            rows.append({"code": code.upper(), "name": names.get(code.upper(), code.upper()),
                         "measures": measures})
    if not rows:
        return None
    return {"measures": [{"key": k, "label": v[0], "measure": v[1]}
                         for k, v in METRO_MEASURES.items()],
            "rows": rows}
