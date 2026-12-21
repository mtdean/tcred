"""One scenario, every model: link a macro shock through the whole credit stack.

`synthesis.transmission.transmit` takes a `MacroShock` into rates, spreads,
corporate and card losses and EBITDA. The models added later each carried
their own stress assumptions (a +2pp unemployment here, a −20% CRE price there),
so a "recession" meant different things on different panels. This layer runs
one `MacroScenario` through all of them, from stored outputs only:

    MacroShock ──transmit──▶ Δpolicy, Δ10y, Δunemployment, ΔHY/IG, Δcorp/card loss, ΔEBITDA
        │  Δreal wage = real_wage_per_core_pp · core-inflation surprise (assumption)
        │  Δhome, used-car, CRE prices = abf_collateral drivers on Δu + overlays
        ▼
    unemployment     baseline 12-month forecast (unemployment_direct) + Δu
    delinquency      per product: level + β_u·Δu + β_rw·Δrw + β_hpi·Δhpi + β_car·Δcar
                     (consumer_delinquency, 90+ and 30+ flows; products without a
                     usable equation, e.g. student loans, are held at baseline)
    spending         discretionary / essential / mixed: β_u·Δu + β_rw·Δrw (consumer_spending)
    CRE              4-quarter forecast shifted by the CRE satellite on Δprice, ΔSLOOS (cre_cycle)
    coverage         per firm size: ICR × (1 + ΔEBITDA) / (1 + β·ΔT-bill / rate paid)
                     (corporate_coverage)

Every number is "baseline + the scenario's shift" over the next 12 months, so
the baseline scenario reproduces each model's own baseline. A section is None
when its model has not run. Smets-Wouters is not linked: its observables
(per-capita growth, deflator inflation) need an inversion that the CCAR path
in `scenarios.ccar` already does separately.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pandas as pd

from macrobot.forecasts.store import ForecastStore
from macrobot.synthesis.transmission import Transmission, TransmissionConfig, transmit

if TYPE_CHECKING:
    from macrobot.synthesis.views import MacroScenario

PRODUCTS = ("mortgage", "heloc", "auto", "card", "other", "student")
GROUPS = ("discretionary", "essential", "mixed")
COVERAGE_CLASSES = ("01", "02", "03", "06", "07", "08", "09", "10", "11", "mm")


@dataclass
class LinkedScenario:
    name: str
    label: str
    drivers: dict[str, float]                       # Δu, Δpolicy, Δ10y, Δrw, Δprices, ΔSLOOS…
    unemployment: dict[str, float] | None = None    # now, baseline 12m, scenario 12m
    delinquency: list[dict] | None = None           # per product × stage
    spending: list[dict] | None = None              # per group
    cre: dict[str, float] | None = None
    coverage: list[dict] | None = None              # per firm-size class
    losses: dict[str, float | None] = field(default_factory=dict)   # corp / card, spreads


def _points(store: ForecastStore, model_id: str) -> dict[str, float]:
    df = store.latest(model_id)
    if df.empty:
        return {}
    df = df.sort_values("horizon").drop_duplicates("variable", keep="last")
    return {str(k): float(v) for k, v in zip(df["variable"], df["point"], strict=True)
            if pd.notna(v)}


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 100 - 1e-6)
    return math.log(p / (100.0 - p))


def _expit(z: float) -> float:
    return 100.0 / (1.0 + math.exp(-z))


def linked_block(store: ForecastStore) -> dict:
    """The linked models' baselines and sensitivities, from stored outputs, as
    plain JSON (also shipped in the Stress Lab kit). A section is None when its
    model has not run."""
    block: dict = {"unemployment": None, "delinquency": None, "spending": None,
                   "cre": None, "coverage": None}
    u = _points(store, "unemployment_direct")
    if "unrate_h12" in u:
        block["unemployment"] = {"now": u.get("unrate_h0", float("nan")),
                                 "baseline_12m": u["unrate_h12"]}
    cd = _points(store, "consumer_delinquency")
    if cd:
        rows = []
        for p in PRODUCTS:
            for stage in ("serious", "early"):
                k = f"cd_{p}_{stage}"
                if f"{k}_level" in cd:
                    rows.append({"product": p, "stage": stage, "level": cd[f"{k}_level"],
                                 "usable": cd.get(f"{k}_usable", 1.0) >= 0.5,
                                 **{f"b_{r}": cd.get(f"{k}_beta_{r}", 0.0)
                                    for r in ("u", "rw", "hpi", "car")}})
        block["delinquency"] = rows
    cs = _points(store, "consumer_spending")
    if cs:
        block["spending"] = [{"group": g, "b_u": cs[f"cs_{g}_beta_u"],
                              "b_rw": cs.get(f"cs_{g}_beta_rw", 0.0)}
                             for g in GROUPS if f"cs_{g}_beta_u" in cs]
    cre = _points(store, "cre_cycle")
    if "cre_dq_h4" in cre and "cre_sat_price_chg4" in cre:
        block["cre"] = {"now": cre.get("cre_dq_h0", float("nan")),
                        "baseline_4q": cre["cre_dq_h4"],
                        "b_price": cre["cre_sat_price_chg4"], "b_sloos": cre["cre_sat_sloos"]}
    cc = _points(store, "corporate_coverage")
    if cc:
        block["coverage"] = [
            {"class": c.upper(), "icr": cc[f"cc_{c}_icr"], "rate_pct": cc[f"cc_{c}_rate_pct"],
             "beta": cc[f"cc_{c}_beta"]}
            for c in COVERAGE_CLASSES
            if {f"cc_{c}_icr", f"cc_{c}_rate_pct", f"cc_{c}_beta"} <= cc.keys()]
    return block


def linked_response(block: dict, drivers: dict[str, float]) -> dict:
    """The linked models under `drivers` (unrate_pp, real_wage_pct,
    home_price_pct, used_car_pct, cre_price_pct, sloos, tbill_pp, ebitda_pct).
    The one place this arithmetic lives: `link_scenario` and the Stress Lab
    kit's reference engine both call it, and TCRED's TypeScript engine mirrors it."""
    du, d_rw = drivers["unrate_pp"], drivers["real_wage_pct"]
    out: dict = {"unemployment": None, "delinquency": None, "spending": None,
                 "cre": None, "coverage": None}
    u = block.get("unemployment")
    if u:
        out["unemployment"] = {"now": u["now"], "baseline_12m": u["baseline_12m"],
                               "scenario_12m": u["baseline_12m"] + du}
    if block.get("delinquency") is not None:
        rows = []
        for r in block["delinquency"]:
            usable = r.get("usable", True)
            d = (r["b_u"] * du + r["b_rw"] * d_rw + r["b_hpi"] * drivers["home_price_pct"]
                 + r["b_car"] * drivers["used_car_pct"]) if usable else 0.0
            lvl = r["level"]
            rows.append({"product": r["product"], "stage": r["stage"], "level": lvl,
                         "usable": usable,
                         "change_pp": d, "stressed": max(lvl + d, 0.0),
                         "change_rel_pct": 100 * d / lvl if lvl > 0 else None})
        out["delinquency"] = rows
    if block.get("spending") is not None:
        out["spending"] = [{"group": r["group"], "change_pct": r["b_u"] * du + r["b_rw"] * d_rw}
                           for r in block["spending"]]
    c = block.get("cre")
    if c:
        out["cre"] = {"now": c["now"], "baseline_4q": c["baseline_4q"],
                      "scenario_4q": _expit(_logit(c["baseline_4q"])
                                            + c["b_price"] * drivers["cre_price_pct"]
                                            + c["b_sloos"] * drivers["sloos"])}
    if block.get("coverage") is not None:
        out["coverage"] = [
            {"class": r["class"], "icr": r["icr"],
             "stressed": r["icr"] * (1 + drivers["ebitda_pct"] / 100)
             / (1 + r["beta"] * drivers["tbill_pp"] / r["rate_pct"])}
            for r in block["coverage"]]
    return out


def link_scenario(store: ForecastStore, scenario: MacroScenario,
                  config: TransmissionConfig | None = None,
                  tx: Transmission | None = None) -> LinkedScenario:
    """Run `scenario` through every linked model's stored sensitivities."""
    from macrobot.synthesis.transmission import MacroShock

    cfg = config or TransmissionConfig()
    shock = scenario.macro or MacroShock()
    if tx is None:
        tx = transmit(store, shock, cfg, vol_mult=scenario.vol_mult,
                      funding_z=scenario.funding_z)
    du = tx.d_unrate_pp
    abf = _points(store, "abf_collateral")

    def driver(key: str, overlay: float) -> float:
        usable = abf.get(f"abf_{key}_usable", 1.0) >= 0.5
        return (abf.get(f"abf_{key}_d_u", 0.0) * du if usable else 0.0) + overlay

    drivers = {"unrate_pp": du, "policy_bp": tx.d_policy_bp, "ten_year_bp": tx.d_10y_bp,
               "tbill_pp": cfg.tbill_per_policy * tx.d_policy_bp / 100.0,
               "real_wage_pct": cfg.real_wage_per_core_pp * shock.core_pce_pp
               + scenario.real_wage_pct,
               "home_price_pct": driver("hpi", scenario.hpi_pct),
               "used_car_pct": driver("car", scenario.car_pct),
               "cre_price_pct": driver("cre_price", scenario.cre_price_pct),
               "sloos": shock.sloos, "ebitda_pct": tx.d_ebitda_pct + scenario.ebitda_pct}
    res = linked_response(linked_block(store), drivers)
    out = LinkedScenario(scenario.name, scenario.label, drivers, **res)
    out.losses = {"corp_loss_pp": tx.d_corp_loss_pp, "card_loss_pp": tx.d_consumer_loss_pp,
                  "hy_oas_pp": tx.d_hy_oas_pp, "ig_oas_pp": tx.d_ig_oas_pp}
    return out


def flatten_linked(res: dict) -> dict[str, float]:
    """Linked results as `section:key` → number (the kit's check format)."""
    flat: dict[str, float] = {}
    if res.get("unemployment"):
        flat["u:scenario_12m"] = res["unemployment"]["scenario_12m"]
    for r in res.get("delinquency") or []:
        flat[f"dq:{r['product']}:{r['stage']}"] = r["stressed"]
    for r in res.get("spending") or []:
        flat[f"sp:{r['group']}"] = r["change_pct"]
    if res.get("cre"):
        flat["cre:scenario_4q"] = res["cre"]["scenario_4q"]
    for r in res.get("coverage") or []:
        flat[f"cov:{r['class']}"] = r["stressed"]
    return flat
