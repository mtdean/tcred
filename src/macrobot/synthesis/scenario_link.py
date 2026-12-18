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
                     (consumer_delinquency, 90+ and 30+ flows)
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
    d_rw = cfg.real_wage_per_core_pp * shock.core_pce_pp + scenario.real_wage_pct
    d_tbill = cfg.tbill_per_policy * tx.d_policy_bp / 100.0
    d_ebitda = tx.d_ebitda_pct + scenario.ebitda_pct

    abf = _points(store, "abf_collateral")

    def driver(key: str, overlay: float) -> float:
        usable = abf.get(f"abf_{key}_usable", 1.0) >= 0.5
        return (abf.get(f"abf_{key}_d_u", 0.0) * du if usable else 0.0) + overlay

    d_hpi = driver("hpi", scenario.hpi_pct)
    d_car = driver("car", scenario.car_pct)
    d_cre = driver("cre_price", scenario.cre_price_pct)
    drivers = {"unrate_pp": du, "policy_bp": tx.d_policy_bp, "ten_year_bp": tx.d_10y_bp,
               "tbill_pp": d_tbill, "real_wage_pct": d_rw, "home_price_pct": d_hpi,
               "used_car_pct": d_car, "cre_price_pct": d_cre, "sloos": shock.sloos,
               "ebitda_pct": d_ebitda}
    out = LinkedScenario(scenario.name, scenario.label, drivers)
    out.losses = {"corp_loss_pp": tx.d_corp_loss_pp, "card_loss_pp": tx.d_consumer_loss_pp,
                  "hy_oas_pp": tx.d_hy_oas_pp, "ig_oas_pp": tx.d_ig_oas_pp}

    u = _points(store, "unemployment_direct")
    if "unrate_h12" in u:
        out.unemployment = {"now": u.get("unrate_h0", float("nan")),
                            "baseline_12m": u["unrate_h12"],
                            "scenario_12m": u["unrate_h12"] + du}

    cd = _points(store, "consumer_delinquency")
    if cd:
        rows = []
        for p in PRODUCTS:
            for stage in ("serious", "early"):
                k = f"cd_{p}_{stage}"
                if f"{k}_level" not in cd:
                    continue
                d = (cd.get(f"{k}_beta_u", 0.0) * du + cd.get(f"{k}_beta_rw", 0.0) * d_rw
                     + cd.get(f"{k}_beta_hpi", 0.0) * d_hpi
                     + cd.get(f"{k}_beta_car", 0.0) * d_car)
                lvl = cd[f"{k}_level"]
                rows.append({"product": p, "stage": stage, "level": lvl, "change_pp": d,
                             "stressed": max(lvl + d, 0.0),
                             "change_rel_pct": 100 * d / lvl if lvl > 0 else None})
        out.delinquency = rows

    cs = _points(store, "consumer_spending")
    if cs:
        out.spending = [{"group": g, "change_pct": cs[f"cs_{g}_beta_u"] * du
                         + cs.get(f"cs_{g}_beta_rw", 0.0) * d_rw}
                        for g in GROUPS if f"cs_{g}_beta_u" in cs]

    cre = _points(store, "cre_cycle")
    if "cre_dq_h4" in cre and "cre_sat_price_chg4" in cre:
        base = cre["cre_dq_h4"]
        out.cre = {"now": cre.get("cre_dq_h0", float("nan")), "baseline_4q": base,
                   "scenario_4q": _expit(_logit(base) + cre["cre_sat_price_chg4"] * d_cre
                                         + cre["cre_sat_sloos"] * shock.sloos)}

    cc = _points(store, "corporate_coverage")
    if cc:
        rows = []
        for c in COVERAGE_CLASSES:
            k = f"cc_{c}"
            if not {f"{k}_icr", f"{k}_rate_pct", f"{k}_beta"} <= cc.keys():
                continue
            icr, rate, beta = cc[f"{k}_icr"], cc[f"{k}_rate_pct"], cc[f"{k}_beta"]
            stressed = icr * (1 + d_ebitda / 100) / (1 + beta * d_tbill / rate)
            rows.append({"class": c.upper(), "icr": icr, "stressed": stressed})
        out.coverage = rows
    return out
