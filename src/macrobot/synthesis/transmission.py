"""Macro → credit transmission: propagate a macro shock into rates, spreads, losses.

Scenarios used to be fixed desk-unit shocks ("+300bp OAS"), so an inflation
spike never reached unemployment, defaults or consumer losses. This layer takes
a *macro* shock and pushes it through estimated stress elasticities stored by
`stress_satellites` (4q-change satellite regressions, 1990+, CLASS-style):

    macro shock (core PCE, unemployment, VIX, SLOOS tightening, term premium)
      │  policy reaction + curve pass-through        (TransmissionConfig — assumptions)
      ▼
    Δpolicy, Δ2y, Δ10y, Δslope, Δunemployment
      │  rates vol × = exp(b_vix·ΔVIX) × overlay,  Δfunding z = b_vix·ΔVIX + overlay
      │  ΔBaa−10y = b_vix·ΔVIX + b_u·Δu + b_slope·Δslope
      │             + b_rvol·ln(rates vol ×) + b_fund·Δfunding z   (satellites)
      ▼
    ΔHY OAS = hy_per_baa·ΔBaa,  ΔIG OAS = ig_per_baa·ΔBaa
      │  Δcorp charge-off = b_u·Δu + b_baa·ΔBaa + b_sloos·ΔSLOOS   (satellite)
      │  Δcard charge-off = b_u·Δu + b_sloos·ΔSLOOS                (satellite)
      ▼
    4q-ahead Δ corporate and consumer loss rates; the rates-vol multiple and
    funding shift also drive the volatility and funding votes in the stance

Why not the forecasting models' own coefficients: those are tuned for paths
(persistent hazards, level fair-value fits on short ICE history) and gave
economically wrong shock responses (a +150bp 10y move *tightened* HY by 105bp;
a recession *lowered* corporate losses). Satellites are estimated on changes,
over several recessions, for exactly this purpose.

The policy-reaction / pass-through numbers are explicit, perturbable
assumptions, not estimates.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from macrobot.forecasts.store import ForecastStore


@dataclass(frozen=True)
class TransmissionConfig:
    """Policy / curve / labor-market reaction assumptions."""

    policy_per_core_pp: float = 1.5      # Taylor principle: policy Δ per pp core PCE
    two_year_passthrough: float = 0.8    # Δ2y per Δpolicy
    ten_year_passthrough: float = 0.4    # Δ10y per Δpolicy (rest absorbed by curve)
    unrate_per_100bp: float = 0.3        # Δunemployment (pp) per +100bp policy, 4q
    # Real-wage change (%) per pp core-inflation surprise within a year: wages
    # catch up with a lag, so about half the surprise is lost in real terms.
    real_wage_per_core_pp: float = -0.5
    tbill_per_policy: float = 1.0        # Δ3m T-bill per Δpolicy (coverage re-pricing)


@dataclass(frozen=True)
class MacroShock:
    """A coherent macro shock (deltas over the next 4 quarters)."""

    core_pce_pp: float = 0.0       # core inflation surprise
    unrate_pp: float = 0.0         # direct labor-market shock (on top of policy effect)
    vix: float = 0.0               # risk-aversion shock (VIX points)
    sloos: float = 0.0             # Δ net % of banks tightening standards
    term_premium_bp: float = 0.0   # 10y term-premium shock (not policy-driven)
    policy_bp: float = 0.0         # direct policy move (on top of the reaction)


@dataclass
class Transmission:
    """Every link in the chain, so the dashboard can show *why*."""

    d_policy_bp: float
    d_2y_bp: float
    d_10y_bp: float
    d_slope_bp: float
    d_unrate_pp: float
    d_baa_pp: float | None
    d_hy_oas_pp: float | None
    d_ig_oas_pp: float | None
    d_corp_loss_pp: float | None      # C&I charge-off rate, 4q change
    d_consumer_loss_pp: float | None  # card charge-off rate, 4q change
    vol_mult: float = 1.0             # rates-vol multiple: VIX-implied × overlay
    d_funding_z: float = 0.0          # funding-stress z shift: VIX-implied + overlay
    d_ebitda_pct: float = 0.0         # corporate EBITDA change implied by Δunemployment


def _satellites(store: ForecastStore) -> dict[str, float]:
    """`sat_*` rows of the latest stress_satellites run, keyed without the prefix."""
    df = store.latest("stress_satellites")
    if df.empty:
        return {}
    pts = df.drop_duplicates("variable", keep="last").set_index("variable")["point"]
    return {k.removeprefix("sat_"): float(v) for k, v in pts.items()}


def transmit(store: ForecastStore, shock: MacroShock,
             config: TransmissionConfig | None = None, *,
             vol_mult: float = 1.0, funding_z: float = 0.0) -> Transmission:
    """Propagate `shock` through the policy assumptions and stored satellites.
    `vol_mult` / `funding_z` are extra rates-vol and funding-stress overlays on
    top of what the VIX move implies; the totals feed the spread equation."""
    cfg = config or TransmissionConfig()
    d_policy = shock.policy_bp + cfg.policy_per_core_pp * shock.core_pce_pp * 100.0
    d_2y = cfg.two_year_passthrough * d_policy
    d_10y = cfg.ten_year_passthrough * d_policy + shock.term_premium_bp
    d_slope = d_10y - d_2y
    d_u = shock.unrate_pp + cfg.unrate_per_100bp * d_policy / 100.0

    c = _satellites(store)
    vol_total = vol_mult * math.exp(c.get("rates_vol_d_vix", 0.0) * shock.vix)
    d_funding = funding_z + c.get("funding_d_vix", 0.0) * shock.vix
    d_baa = d_hy = d_ig = corp = cons = None
    if {"spread_d_vix", "spread_d_u", "spread_d_slope"} <= c.keys():
        d_baa = (c["spread_d_vix"] * shock.vix + c["spread_d_u"] * d_u
                 + c["spread_d_slope"] * d_slope / 100.0
                 + c.get("spread_d_log_rvol", 0.0) * math.log(vol_total)
                 + c.get("spread_d_funding_z", 0.0) * d_funding)
        d_hy = c.get("hy_per_baa", 4.0) * d_baa
        d_ig = c.get("ig_per_baa", 1.0) * d_baa
        if {"corp_loss_d_u", "corp_loss_d_baa"} <= c.keys():
            corp = (c["corp_loss_d_u"] * d_u + c["corp_loss_d_baa"] * d_baa
                    + c.get("corp_loss_sloos_ci", 0.0) * shock.sloos)
    if {"consumer_loss_d_u", "consumer_loss_sloos_card"} <= c.keys():
        cons = c["consumer_loss_d_u"] * d_u + c["consumer_loss_sloos_card"] * shock.sloos
    return Transmission(
        d_policy_bp=d_policy, d_2y_bp=d_2y, d_10y_bp=d_10y, d_slope_bp=d_slope,
        d_unrate_pp=d_u, d_baa_pp=d_baa, d_hy_oas_pp=d_hy, d_ig_oas_pp=d_ig,
        d_corp_loss_pp=corp, d_consumer_loss_pp=cons,
        vol_mult=float(vol_total), d_funding_z=d_funding,
        d_ebitda_pct=c.get("ebitda_d_u", 0.0) * d_u,
    )
