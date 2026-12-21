"""Smets-Wouters (2007) medium-scale New Keynesian DSGE model.

Sticky prices & wages with indexation, habit formation, investment adjustment costs,
variable capital utilization and fixed costs, driven by 7 orthogonal structural shocks
(productivity, risk premium, exogenous spending, investment-specific, monetary, price
markup, wage markup). Linearized equations transcribed from the canonical SW2007 Dynare
replication; solved with the auto-selecting linear-RE solver in `macrobot.solvers`
(scipy gensys / QZ when available, numpy matrix-quadratic iterator as fallback) and
scored with the Kalman likelihood (`macrobot.estimation.kalman_loglik`).

Paper note: knowledge/papers/ (add via /add-paper smets-wouters-2007)
Reproduction target: posterior-mean IRFs / posteriors on 1966-2004 US data. Full Bayesian
estimation runs on the user's machine (needs FRED data + MCMC); see scripts/estimate_sw.py.

VALIDATION STATUS: the DSGE *machinery* (solver, IRFs, Kalman likelihood) is verified
offline on the small NK model (`nk_small.py`). For SW, `solve()` reports determinacy and
`irf()` the responses; the monetary-shock IRF sign check is asserted in tests. Checked on
FRED data 2026-12-18 (after fixing the risk-premium scaling in the Euler rows): at the
posterior means the 1966-2004 log-likelihood is −947 (SW2007 report a log marginal data
density of about −923 for that sample), and every smoothed shock has a standard deviation
within 0.94-1.37 of its calibrated σ. The monetary-shock IRFs match SW2007 Fig 4 within
calibration drift (`test_sw_monetary_shock_peak_magnitudes_match_swfig4`).

Historical shock decomposition (`historical_decomposition`): smoothed structural shocks
from the Durbin-Koopman disturbance smoother, propagated shock by shock through the state
equation; the parts add up exactly to each observable. On FRED data it attributes the
2008Q4 GDP collapse mainly to risk-premium, investment and spending shocks, 1974
inflation to price- and wage-markup shocks, and the 1980-81 rate spikes to monetary
shocks; wage markups carry 61% of the 1966-2004 inflation contribution variance,
in line with SW2007's finding that markup shocks dominate inflation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.estimation import disturbance_smoother, kalman_loglik, kalman_smoother
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport
from macrobot.solvers import impulse_response, solve_linear_re
from macrobot.solvers.linre import REState

# Endogenous variables: flex-price block, sticky-price block, shock states, MA aux.
VARS = [
    # flexible-price economy
    "rkf", "zcapf", "kf", "kpf", "invef", "pkf", "cf", "yf", "labf", "wf", "rrf",
    # sticky-price economy
    "mc", "rk", "zcap", "k", "kp", "inve", "pk", "c", "y", "lab", "pinf", "w", "r",
    # exogenous shock processes
    "a", "b", "g", "qs", "ms", "spinf", "sw",
    # ARMA markup innovation carriers
    "epinfma", "ewma",
]
SHOCKS = ["ea", "eb", "eg", "eqs", "em", "epinf", "ew"]
# Plain names for reports. A positive `eb` is a *fall* in the risk premium.
SHOCK_LABELS = {
    "ea": "productivity", "eb": "risk premium", "eg": "exogenous spending",
    "eqs": "investment-specific", "em": "monetary policy", "epinf": "price markup",
    "ew": "wage markup", "constant": "steady state", "initial": "initial condition",
}
IX = {v: i for i, v in enumerate(VARS)}
SK = {s: i for i, s in enumerate(SHOCKS)}

OBSERVABLES = ["dy", "dc", "dinve", "dw", "pinfobs", "robs", "labobs"]

PAPER = PaperRef(
    authors="Smets, Wouters", year=2007,
    title="Shocks and Frictions in US Business Cycles: A Bayesian DSGE Approach",
    link="https://www.aeaweb.org/articles?id=10.1257/aer.97.3.586",
)


@dataclass(frozen=True)
class SmetsWoutersParams(ModelConfig):
    """Deep parameters at the SW2007 posterior means (Table 1A/1B). Perturb a copy for
    scenarios; never mutate the baseline."""

    # structural
    csadjcost: float = 5.74    # investment adjustment cost (φ)
    csigma: float = 1.38       # intertemporal elasticity inverse (σ_c)
    chabb: float = 0.71        # habit (h)
    cprobw: float = 0.70       # Calvo wages (ξ_w)
    csigl: float = 1.83        # labor supply elasticity inverse (σ_l)
    cprobp: float = 0.66       # Calvo prices (ξ_p)
    cindw: float = 0.58        # wage indexation (ι_w)
    cindp: float = 0.24        # price indexation (ι_p)
    czcap: float = 0.54        # capital utilization cost (ψ)
    cfc: float = 1.60          # fixed cost / gross markup (Φ)
    crpi: float = 2.04         # Taylor: inflation
    crr: float = 0.81          # Taylor: smoothing (ρ)
    cry: float = 0.08          # Taylor: output gap
    crdy: float = 0.22         # Taylor: output-gap growth
    # steady state / trend
    constepinf: float = 0.78   # ss inflation (quarterly %)
    constebeta: float = 0.16   # 100(1/β - 1)
    constelab: float = 0.53    # ss hours
    ctrend: float = 0.43       # trend growth (quarterly %)
    calfa: float = 0.19        # capital share (α)
    # fixed
    cdelta: float = 0.025      # depreciation
    clandaw: float = 1.5       # ss wage markup
    cg: float = 0.18           # ss exogenous spending share
    curvp: float = 10.0        # Kimball goods-market curvature
    curvw: float = 10.0        # Kimball labor-market curvature
    # shock persistence / MA / std
    crhoa: float = 0.95
    crhob: float = 0.22
    crhog: float = 0.97
    crhoqs: float = 0.71
    crhoms: float = 0.12
    crhopinf: float = 0.90
    crhow: float = 0.97
    cmap: float = 0.74         # price-markup MA (μ_p)
    cmaw: float = 0.88         # wage-markup MA (μ_w)
    cgy: float = 0.52          # spending response to productivity (ρ_ga)
    sig_ea: float = 0.45
    sig_eb: float = 0.24
    sig_eg: float = 0.52
    sig_eqs: float = 0.45
    sig_em: float = 0.24
    sig_epinf: float = 0.14
    sig_ew: float = 0.24


# SW2007 prior table (Table 1A/1B): distribution, mean, std. Kept as data for estimation.
SW_PRIORS: dict[str, tuple[str, float, float]] = {
    "csadjcost": ("normal", 4.0, 1.5),
    "csigma": ("normal", 1.5, 0.375),
    "chabb": ("beta", 0.7, 0.1),
    "cprobw": ("beta", 0.5, 0.1),
    "csigl": ("normal", 2.0, 0.75),
    "cprobp": ("beta", 0.5, 0.1),
    "cindw": ("beta", 0.5, 0.15),
    "cindp": ("beta", 0.5, 0.15),
    "czcap": ("beta", 0.5, 0.15),
    "cfc": ("normal", 1.25, 0.125),
    "crpi": ("normal", 1.5, 0.25),
    "crr": ("beta", 0.75, 0.10),
    "cry": ("normal", 0.125, 0.05),
    "crdy": ("normal", 0.125, 0.05),
    "constepinf": ("gamma", 0.625, 0.1),
    "constebeta": ("gamma", 0.25, 0.1),
    "constelab": ("normal", 0.0, 2.0),
    "ctrend": ("normal", 0.4, 0.1),
    "calfa": ("normal", 0.3, 0.05),
    "crhoa": ("beta", 0.5, 0.2),
    "crhob": ("beta", 0.5, 0.2),
    "crhog": ("beta", 0.5, 0.2),
    "crhoqs": ("beta", 0.5, 0.2),
    "crhoms": ("beta", 0.5, 0.2),
    "crhopinf": ("beta", 0.5, 0.2),
    "crhow": ("beta", 0.5, 0.2),
    "cmap": ("beta", 0.5, 0.2),
    "cmaw": ("beta", 0.5, 0.2),
    "cgy": ("normal", 0.5, 0.25),
    "sig_ea": ("invgamma", 0.1, 2.0),
    "sig_eb": ("invgamma", 0.1, 2.0),
    "sig_eg": ("invgamma", 0.1, 2.0),
    "sig_eqs": ("invgamma", 0.1, 2.0),
    "sig_em": ("invgamma", 0.1, 2.0),
    "sig_epinf": ("invgamma", 0.1, 2.0),
    "sig_ew": ("invgamma", 0.1, 2.0),
}


def _composites(p: SmetsWoutersParams) -> dict[str, float]:
    """Steady-state composite parameters used in the linearized coefficients."""
    cgamma = 1 + p.ctrend / 100
    cbeta = 1 / (1 + p.constebeta / 100)
    ctou = p.cdelta
    cbetabar = cbeta * cgamma ** (-p.csigma)
    crk = (cbeta ** (-1)) * (cgamma ** p.csigma) - (1 - ctou)
    cw = (p.calfa ** p.calfa * (1 - p.calfa) ** (1 - p.calfa)
          / (p.cfc * crk ** p.calfa)) ** (1 / (1 - p.calfa))
    cikbar = 1 - (1 - ctou) / cgamma
    clk = ((1 - p.calfa) / p.calfa) * (crk / cw)
    cky = p.cfc * clk ** (p.calfa - 1)
    cik = cikbar * cgamma
    ciy = cik * cky
    ccy = 1 - p.cg - cik * cky
    crkky = crk * cky
    cwhlc = (1 / p.clandaw) * (1 - p.calfa) / p.calfa * crk * cky / ccy
    return dict(cgamma=cgamma, cbeta=cbeta, ctou=ctou, cbetabar=cbetabar, crk=crk, cw=cw,
                cikbar=cikbar, cky=cky, ciy=ciy, ccy=ccy, crkky=crkky, cwhlc=cwhlc)


def build_canonical(
    p: SmetsWoutersParams,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (A, B, C, D) for A E_t y_{t+1} + B y_t + C y_{t-1} + D ε_t = 0.

    Equations transcribed from the canonical Smets_Wouters_2007.mod (flexible block,
    sticky block, shock processes). Each equation is written `expr = 0`; coefficients on
    forward/current/lag terms go to A/B/C and on innovations to D.
    """
    n, k = len(VARS), len(SHOCKS)
    A = np.zeros((n, n))
    B = np.zeros((n, n))
    C = np.zeros((n, n))
    D = np.zeros((n, k))
    cc = _composites(p)
    cgamma, cbetabar, ctou = cc["cgamma"], cc["cbetabar"], cc["ctou"]
    crk, cikbar = cc["crk"], cc["cikbar"]
    ccy, ciy, crkky, cwhlc = cc["ccy"], cc["ciy"], cc["crkky"], cc["cwhlc"]
    csig, chab = p.csigma, p.chabb
    h_g = chab / cgamma

    row = 0

    def setrow(
        cur: dict[str, float] | None = None,
        fwd: dict[str, float] | None = None,
        lag: dict[str, float] | None = None,
        shk: dict[str, float] | None = None,
    ) -> None:
        nonlocal row
        for v, val in (cur or {}).items():
            B[row, IX[v]] += val
        for v, val in (fwd or {}).items():
            A[row, IX[v]] += val
        for v, val in (lag or {}).items():
            C[row, IX[v]] += val
        for s, val in (shk or {}).items():
            D[row, SK[s]] += val
        row += 1

    # ---- flexible-price economy ----
    # E1: a + calfa*rkf + (1-calfa)*wf - mc_f(=0)... mc flex = 0:  calfa*rkf+(1-calfa)*wf - a = 0
    setrow(cur={"rkf": p.calfa, "wf": 1 - p.calfa, "a": -1.0})
    # E2: zcapf - (1-czcap)/czcap * rkf = 0
    setrow(cur={"zcapf": 1.0, "rkf": -(1 - p.czcap) / p.czcap})
    # E3: rkf - (wf + labf - kf) = 0
    setrow(cur={"rkf": 1.0, "wf": -1.0, "labf": -1.0, "kf": 1.0})
    # E4: kf - (kpf(-1) + zcapf) = 0
    setrow(cur={"kf": 1.0, "zcapf": -1.0}, lag={"kpf": -1.0})
    # E5: invef - [1/(1+cbetabar*cgamma)]*(invef(-1)+cbetabar*cgamma*invef(+1)+(1/(cgamma^2*φ))*pkf) - qs = 0  # noqa: E501
    d5 = 1 + cbetabar * cgamma
    setrow(cur={"invef": 1.0, "pkf": -(1 / (cgamma ** 2 * p.csadjcost)) / d5, "qs": -1.0},
           fwd={"invef": -(cbetabar * cgamma) / d5}, lag={"invef": -(1 / d5)})
    # E6: pkf + rrf - (crk/(crk+1-ctou))*rkf(+1) - ((1-ctou)/(crk+1-ctou))*pkf(+1) - r_premium*b = 0
    #     pkf = -rrf + (crk/(crk+1-ctou))*rkf(+1)+((1-ctou)/(crk+1-ctou))*pkf(+1) + rp*b
    rp = (1 / ((1 - h_g) / (csig * (1 + h_g))))
    setrow(cur={"pkf": 1.0, "rrf": 1.0, "b": -rp},
           fwd={"rkf": -(crk / (crk + 1 - ctou)), "pkf": -((1 - ctou) / (crk + 1 - ctou))})
    # E7: consumption Euler (flex), as in SW2007's own code:
    #     cf = a7·cf(-1) + b7·cf(+1) + c7·(labf − labf(+1)) − d7·rrf + b
    # `b` is the paper's risk-premium wedge rescaled to consumption units
    # (b = −d7·ε^b), which is why it enters E6/E17 with 1/d7 and why the
    # posterior σ_b = 0.24 is in these units. A positive `b` is a *fall* in the
    # risk premium: consumption and investment both rise. (Until 2026-12-18 this
    # row used `+d7·b`, rate units, while E6/E17 kept consumption units, so `b`
    # cut consumption but raised investment, and the smoothed `b` shocks ran at
    # 10× their calibrated size.)
    a7 = h_g / (1 + h_g)
    b7 = 1 / (1 + h_g)
    c7 = (csig - 1) * cwhlc / (csig * (1 + h_g))
    d7 = (1 - h_g) / (csig * (1 + h_g))
    setrow(cur={"cf": 1.0, "labf": -c7, "rrf": d7, "b": -1.0},
           fwd={"cf": -b7, "labf": c7}, lag={"cf": -a7})
    # E8: yf - (ccy*cf + ciy*invef + g + crkky*zcapf) = 0
    setrow(cur={"yf": 1.0, "cf": -ccy, "invef": -ciy, "g": -1.0, "zcapf": -crkky})
    # E9: yf - cfc*(calfa*kf + (1-calfa)*labf + a) = 0
    setrow(cur={"yf": 1.0, "kf": -p.cfc * p.calfa, "labf": -p.cfc * (1 - p.calfa),
                "a": -p.cfc})
    # E10: wf - (csigl*labf + (1/(1-h_g))*cf - (h_g/(1-h_g))*cf(-1)) = 0
    setrow(cur={"wf": 1.0, "labf": -p.csigl, "cf": -(1 / (1 - h_g))},
           lag={"cf": (h_g / (1 - h_g))})
    # E11: kpf - ((1-cikbar)*kpf(-1) + cikbar*invef + cikbar*cgamma^2*φ*qs) = 0
    setrow(cur={"kpf": 1.0, "invef": -cikbar, "qs": -cikbar * cgamma ** 2 * p.csadjcost},
           lag={"kpf": -(1 - cikbar)})

    # ---- sticky-price economy ----
    # E12: mc - (calfa*rk + (1-calfa)*w - a) = 0
    setrow(cur={"mc": 1.0, "rk": -p.calfa, "w": -(1 - p.calfa), "a": 1.0})
    # E13
    setrow(cur={"zcap": 1.0, "rk": -(1 - p.czcap) / p.czcap})
    # E14
    setrow(cur={"rk": 1.0, "w": -1.0, "lab": -1.0, "k": 1.0})
    # E15
    setrow(cur={"k": 1.0, "zcap": -1.0}, lag={"kp": -1.0})
    # E16 investment (sticky)
    setrow(cur={"inve": 1.0, "pk": -(1 / (cgamma ** 2 * p.csadjcost)) / d5, "qs": -1.0},
           fwd={"inve": -(cbetabar * cgamma) / d5}, lag={"inve": -(1 / d5)})
    # E17 value of capital (sticky): pk = -(r - pinf(+1)) + rp*b + (crk/(crk+1-ctou))*rk(+1) + ((1-ctou)/(crk+1-ctou))*pk(+1)  # noqa: E501
    setrow(cur={"pk": 1.0, "r": 1.0, "b": -rp},
           fwd={"pinf": -1.0, "rk": -(crk / (crk + 1 - ctou)),
                "pk": -((1 - ctou) / (crk + 1 - ctou))})
    # E18 consumption Euler (sticky), real rate = r - E_t π_{t+1}; `b` as in E7.
    setrow(cur={"c": 1.0, "lab": -c7, "r": d7, "b": -1.0},
           fwd={"c": -b7, "lab": c7, "pinf": -d7}, lag={"c": -a7})
    # E19
    setrow(cur={"y": 1.0, "c": -ccy, "inve": -ciy, "g": -1.0, "zcap": -crkky})
    # E20
    setrow(cur={"y": 1.0, "k": -p.cfc * p.calfa, "lab": -p.cfc * (1 - p.calfa), "a": -p.cfc})
    # E21 Phillips curve
    dp = 1 + cbetabar * cgamma * p.cindp
    slope_p = ((1 - p.cprobp) * (1 - cbetabar * cgamma * p.cprobp) / p.cprobp) \
        / ((p.cfc - 1) * p.curvp + 1)
    setrow(cur={"pinf": 1.0, "mc": -(slope_p / dp), "spinf": -1.0},
           fwd={"pinf": -(cbetabar * cgamma) / dp}, lag={"pinf": -(p.cindp / dp)})
    # E22 wage equation
    dw = 1 + cbetabar * cgamma
    slope_w = (1 - p.cprobw) * (1 - cbetabar * cgamma * p.cprobw) \
        / ((1 + cbetabar * cgamma) * p.cprobw) / ((p.clandaw - 1) * p.curvw + 1)
    # w = (1/dw)*w(-1) + (cbetabar*cgamma/dw)*w(+1) + (cindw/dw)*pinf(-1)
    #     - ((1+cbetabar*cgamma*cindw)/dw)*pinf + (cbetabar*cgamma/dw)*pinf(+1)
    #     + slope_w*(csigl*lab + (1/(1-h_g))*c - (h_g/(1-h_g))*c(-1) - w) + sw
    setrow(
        cur={"w": 1.0 - (-slope_w),  # move +slope_w*(-w) to LHS: w*(1+slope_w)
             "pinf": (1 + cbetabar * cgamma * p.cindw) / dw,
             "lab": -slope_w * p.csigl, "c": -slope_w * (1 / (1 - h_g)),
             "sw": -1.0},
        fwd={"w": -(cbetabar * cgamma) / dw, "pinf": -(cbetabar * cgamma) / dw},
        lag={"w": -(1 / dw), "pinf": -(p.cindw / dw), "c": slope_w * (h_g / (1 - h_g))},
    )
    # E23 Taylor rule: r = crpi*(1-crr)*pinf + cry*(1-crr)*(y-yf) + crdy*((y-yf)-(y(-1)-yf(-1))) + crr*r(-1) + ms  # noqa: E501
    setrow(
        cur={"r": 1.0, "pinf": -p.crpi * (1 - p.crr),
             "y": -(p.cry * (1 - p.crr) + p.crdy), "yf": (p.cry * (1 - p.crr) + p.crdy),
             "ms": -1.0},
        lag={"r": -p.crr, "y": p.crdy, "yf": -p.crdy},
    )

    # ---- shock processes ----
    setrow(cur={"a": 1.0}, lag={"a": -p.crhoa}, shk={"ea": -1.0})                       # E24
    setrow(cur={"b": 1.0}, lag={"b": -p.crhob}, shk={"eb": -1.0})                       # E25
    setrow(cur={"g": 1.0}, lag={"g": -p.crhog}, shk={"eg": -1.0, "ea": -p.cgy})         # E26
    setrow(cur={"qs": 1.0}, lag={"qs": -p.crhoqs}, shk={"eqs": -1.0})                   # E27
    setrow(cur={"ms": 1.0}, lag={"ms": -p.crhoms}, shk={"em": -1.0})                    # E28
    setrow(cur={"spinf": 1.0, "epinfma": -1.0}, lag={"spinf": -p.crhopinf,             # E29
                                                     "epinfma": p.cmap})
    setrow(cur={"epinfma": 1.0}, shk={"epinf": -1.0})                                   # E30
    setrow(cur={"sw": 1.0, "ewma": -1.0}, lag={"sw": -p.crhow, "ewma": p.cmaw})        # E31
    setrow(cur={"ewma": 1.0}, shk={"ew": -1.0})                                         # E32
    # E33 capital stock (sticky)
    setrow(cur={"kp": 1.0, "inve": -cikbar, "qs": -cikbar * cgamma ** 2 * p.csadjcost},
           lag={"kp": -(1 - cikbar)})

    assert row == n, f"built {row} equations, expected {n}"
    return A, B, C, D


def measurement(p: SmetsWoutersParams) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Measurement: 7 observables as functions of [y_t ; y_{t-1}] plus constants.

    Returns (Z, d, obs_names) where the state is augmented to s_t=[y_t, y_{t-1}] (2n) so
    growth rates can use the lag. Z is (7, 2n), d is the constant vector (7,).
    """
    n = len(VARS)
    Z = np.zeros((len(OBSERVABLES), 2 * n))
    d = np.zeros(len(OBSERVABLES))

    def diff(obs_i: int, var: str, const: float) -> None:
        Z[obs_i, IX[var]] = 1.0            # y_t
        Z[obs_i, n + IX[var]] = -1.0       # y_{t-1}
        d[obs_i] = const

    def level(obs_i: int, var: str, const: float) -> None:
        Z[obs_i, IX[var]] = 1.0
        d[obs_i] = const

    diff(0, "y", p.ctrend)
    diff(1, "c", p.ctrend)
    diff(2, "inve", p.ctrend)
    diff(3, "w", p.ctrend)
    level(4, "pinf", p.constepinf)
    conster = (cc_cr(p) - 1) * 100
    level(5, "r", conster)
    level(6, "lab", p.constelab)
    return Z, d, list(OBSERVABLES)


def cc_cr(p: SmetsWoutersParams) -> float:
    cc = _composites(p)
    return (1 + p.constepinf / 100) / cc["cbetabar"]


def assemble_observables(start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """Build the 7 SW observables from FRED, quarterly (SW2007 data appendix).

    - real GDP / consumption: 100·Δlog of the per-capita series
    - real fixed investment: 100·Δlog(FPI / GDPDEF) per capita (SW2007 uses real
      *fixed* private investment, not GPDIC1 with its inventory swings)
    - real wage growth: 100·Δlog(COMPNFB / GDPDEF) (SW2007 §II.B)
    - inflation: 100·Δlog(GDPDEF) (quarterly %)
    - federal funds rate: quarterly % (annualized FFR / 4)
    - hours: 100·log(HOANBS / pop), demeaned (stationary in SW2007)
    """
    from macrobot.data.fred import FredSource

    ids = ["GDPC1", "PCECC96", "FPI", "COMPNFB", "GDPDEF", "FEDFUNDS",
           "HOANBS", "CNP16OV"]
    fetch: dict[str, date] = {}
    if start is not None:
        fetch["start"] = start
    if end is not None:
        fetch["end"] = end
    raw_m = FredSource().get_panel(ids, **fetch).frame
    raw = raw_m.resample("QE").last()
    # Timing honesty: FRED dates quarterly series at the quarter *start*, so a
    # sample truncated mid-quarter would otherwise leak that quarter's GDP into
    # a row built from partial monthly data (same guard as DFM/BVAR from_fred).
    raw = raw.loc[raw.index <= raw_m.index.max()]
    pop = raw["CNP16OV"]
    real_fixed_inv = raw["FPI"] / raw["GDPDEF"]
    real_wage = raw["COMPNFB"] / raw["GDPDEF"]

    def pc_growth(x: pd.Series) -> pd.Series:  # 100 * Δlog per-capita
        return 100 * np.log(x / pop).diff()

    df = pd.DataFrame({
        "dy": pc_growth(raw["GDPC1"]),
        "dc": pc_growth(raw["PCECC96"]),
        "dinve": pc_growth(real_fixed_inv),
        "dw": 100 * np.log(real_wage).diff(),
        "pinfobs": 100 * np.log(raw["GDPDEF"]).diff(),
        "robs": raw["FEDFUNDS"] / 4.0,
        "labobs": 100 * np.log(raw["HOANBS"] / pop),
    }).dropna()
    df["labobs"] = df["labobs"] - df["labobs"].mean()  # demean hours
    return df


class SmetsWoutersModel(MacroModel):
    model_id = "smets_wouters_2007"
    paper = PAPER

    def __init__(self, config: SmetsWoutersParams | None = None) -> None:
        self.config: SmetsWoutersParams = config or SmetsWoutersParams()
        self._state: REState | None = None
        # (filtered terminal augmented state, its covariance, observables frame)
        self._cond: tuple[np.ndarray, np.ndarray, pd.DataFrame] | None = None

    def required_series(self) -> list[str]:
        # 7 observables built from FRED in from_fred(); see scripts/estimate_sw.py.
        return ["GDPC1", "PCECC96", "GPDIC1", "CES0500000003", "PCEPILFE", "FEDFUNDS", "HOANBS"]

    def solve(self) -> REState:
        """Solve the model at the current parameters; returns the REState (cached)."""
        self._state = solve_linear_re(*build_canonical(self.config))
        return self._state

    @property
    def state(self) -> REState:
        """The solved REState, solving at the current parameters on first use."""
        return self._state if self._state is not None else self.solve()

    def fit(self, data: object) -> SmetsWoutersModel:
        # "Fitting" here = solving at the calibrated posterior means. Bayesian estimation
        # (RWMH over SW_PRIORS using loglik) runs via scripts/estimate_sw.py.
        self.solve()
        return self

    def irf(self, shock: str, horizon: int = 40) -> pd.DataFrame:
        """Impulse responses (horizon+1 x n_vars) to a one-std `shock`."""
        if self._state is None:
            self.solve()
        scale = getattr(self.config, f"sig_{shock}", 1.0)
        resp = impulse_response(self.state, SHOCKS.index(shock), horizon, scale=scale)
        return pd.DataFrame(resp, columns=VARS)

    def _state_space(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[str]]:
        """Augmented state space s_t=[y_t, y_{t-1}]: returns (T, RQR', Z, d, obs)."""
        if self._state is None:
            self.solve()
        n = len(VARS)
        P, Q = self.state.P, self.state.Q
        T = np.zeros((2 * n, 2 * n))
        T[:n, :n] = P
        T[n:, :n] = np.eye(n)
        R = np.zeros((2 * n, len(SHOCKS)))
        R[:n, :] = Q
        Qcov = np.diag([getattr(self.config, f"sig_{s}") ** 2 for s in SHOCKS])
        Z, d, obs = measurement(self.config)
        return T, R @ Qcov @ R.T, Z, d, obs

    def loglik(self, observations: pd.DataFrame) -> float:
        """Gaussian log-likelihood of the 7 observables given the current parameters."""
        T, RQR, Z, d, obs = self._state_space()
        y = observations[obs].to_numpy() - d  # subtract measurement constants
        H = np.zeros((len(obs), len(obs)))
        return kalman_loglik(y, Z, H, T, np.eye(T.shape[0]), RQR)

    def fit_observables(self, observations: pd.DataFrame) -> SmetsWoutersModel:
        """Condition the solved model on observed data: Kalman-filter the 7
        observables (at the calibrated posterior-mean parameters — no
        re-estimation) and keep the terminal filtered state + covariance, so
        `forecast()` can emit a data-conditional path instead of IRF diagnostics."""
        T, RQR, Z, d, obs = self._state_space()
        y = observations[obs].to_numpy() - d
        ks = kalman_smoother(y, Z, np.zeros((len(obs), len(obs))), T, RQR)
        # Smoother output at the final date equals the filtered state at T.
        self._cond = (ks.a_smooth[-1], ks.V_smooth[-1], observations)
        return self

    @classmethod
    def from_fred(
        cls,
        config: SmetsWoutersParams | None = None,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> SmetsWoutersModel:
        """Solve at the calibrated posterior means and condition on the FRED
        observables (default sample 1966+ per SW2007). Parameters are NOT
        re-estimated live — the forecast is the structural model's view given
        current data at dated (1966-2004 posterior-mean) parameters."""
        model = cls(config)
        model.solve()
        return model.fit_observables(assemble_observables(start or date(1966, 1, 1), end))

    def forecast(self, horizon: int) -> Forecast:
        """Data-conditional observable path when `fit_observables`/`from_fred` has
        run (one row per observable per quarter h=1..horizon, with bands from the
        forecast-error covariance), plus determinacy / IRF-peak diagnostics.
        Without conditioning data, only the diagnostics are emitted."""
        if self._state is None:
            self.solve()
        rows: list[dict] = []

        if self._cond is not None:
            s, Pcov, _ = self._cond
            T, RQR, Z, d, obs = self._state_space()
            s_h = s.copy()
            P_h = Pcov.copy()
            for h in range(1, horizon + 1):
                s_h = T @ s_h
                P_h = T @ P_h @ T.T + RQR
                points = Z @ s_h + d
                sds = np.sqrt(np.maximum(np.diag(Z @ P_h @ Z.T), 0.0))
                for name, pt, sd in zip(obs, points, sds, strict=True):
                    rows.append({
                        "variable": name, "horizon": h,
                        "point": float(pt),
                        "lower": float(pt - 1.96 * sd),
                        "upper": float(pt + 1.96 * sd),
                    })

        m = self.irf("em", horizon=max(horizon, 12))
        rows.extend([
            {"variable": "determinate", "horizon": 0,
             "point": float(self.state.determinate), "lower": np.nan, "upper": np.nan},
            {"variable": "irf_y_to_monetary_peak", "horizon": horizon,
             "point": float(m["y"].min()), "lower": np.nan, "upper": np.nan},
            {"variable": "irf_pinf_to_monetary_peak", "horizon": horizon,
             "point": float(m["pinf"].min()), "lower": np.nan, "upper": np.nan},
        ])
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    # --- historical shock decomposition ---------------------------------------------

    def smoothed_shocks(self, observations: pd.DataFrame | None = None) -> pd.DataFrame:
        """E[ε_t | all data] for the 7 structural shocks, one row per quarter, in
        the shocks' own units (divide by `sig_*` for standard deviations).

        From the Durbin-Koopman disturbance smoother. The first quarter is NaN:
        its state is the initial condition in `historical_decomposition`.
        """
        obs_frame = self._observations(observations)
        eps, _ = self._disturbances(obs_frame)
        return pd.DataFrame(eps, index=obs_frame.index, columns=list(SHOCKS))

    def historical_decomposition(self, observations: pd.DataFrame | None = None
                                 ) -> pd.DataFrame:
        """Each observable split into the contribution of every structural shock.

        With s_t = T·s_{t−1} + R·ε_t and the smoothed state s_0 at the first
        quarter:

            obs_t = d + Z·T^t·s_0 + Σ_k Σ_{j=1..t} Z·T^{t−j}·R[:, k]·ε_{j,k}

        so each quarter's observable equals `constant` (the measurement
        constant d: trend growth, mean inflation and rate) + `initial` (the
        decaying effect of the state at the start of the sample) + one term per
        shock. The smoothed states obey the transition equation exactly, so the
        parts add up to the observable (to numerical precision, since H = 0).
        Smets & Wouters (2007, §V) use this decomposition to attribute output
        growth and inflation to shocks. Long format: (date, observable,
        component, value).
        """
        obs_frame = self._observations(observations)
        eps, s0 = self._disturbances(obs_frame)
        T, _, Z, d, obs = self._state_space()
        n, k = len(VARS), len(SHOCKS)
        R = np.zeros((2 * n, k))
        R[:n, :] = self.state.Q
        contrib = np.zeros((k, 2 * n))
        init = s0.copy()
        rows: list[dict] = []
        for t, when in enumerate(obs_frame.index):
            if t > 0:
                init = T @ init
                contrib = contrib @ T.T + (R * eps[t]).T
            parts = {"constant": d, "initial": Z @ init}
            for j, shock in enumerate(SHOCKS):
                parts[shock] = Z @ contrib[j]
            for comp, vec in parts.items():
                for i, name in enumerate(obs):
                    rows.append({"date": when, "observable": name, "component": comp,
                                 "value": float(vec[i])})
        return pd.DataFrame(rows)

    def _observations(self, observations: pd.DataFrame | None) -> pd.DataFrame:
        if observations is not None:
            return observations[OBSERVABLES].dropna()
        if self._cond is None:
            raise RuntimeError("no observations: pass them or build with from_fred()")
        return self._cond[2][OBSERVABLES].dropna()

    def _disturbances(self, observations: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        """(ε̂ with row t the shock that moves the state into quarter t, s_0)."""
        T, _, Z, d, obs = self._state_space()
        n, k = len(VARS), len(SHOCKS)
        R = np.zeros((2 * n, k))
        R[:n, :] = self.state.Q
        Qe = np.diag([getattr(self.config, f"sig_{s}") ** 2 for s in SHOCKS])
        y = observations[obs].to_numpy() - d
        ds = disturbance_smoother(y, Z, np.zeros((len(obs), len(obs))), T, R, Qe)
        eps = np.full((len(y), k), np.nan)
        eps[1:] = ds.eta[:-1]
        return eps, ds.a_smooth[0]

    # --- scenario simulation & observable inversion --------------------------------

    def simulate(self, shocks: object) -> Forecast:
        """Run a structural-shock sequence and emit a long-form `Forecast`.

        `shocks` is a `macrobot.scenarios.ShockSequence` whose columns are a subset
        of `SHOCKS`. Missing shock columns are treated as zero (no innovation that
        period). The model starts from the steady state (y_0 = 0) and propagates
        y_t = P·y_{t-1} + Q·ε_t for t = 1..T; observables are then computed via the
        same augmented-state measurement equation used by the Kalman likelihood.
        The returned frame has one row per (variable, step) covering both the
        endogenous variables `VARS` and the model observables `OBSERVABLES`.
        """
        from macrobot.scenarios.base import ShockSequence

        if not isinstance(shocks, ShockSequence):
            raise TypeError(f"SW.simulate expects ShockSequence, got {type(shocks).__name__}")
        if self._state is None:
            self.solve()
        P, Q = self.state.P, self.state.Q
        n, k = len(VARS), len(SHOCKS)

        # Align provided shock columns to the model's canonical SHOCKS order; missing → 0.
        eps = np.zeros((shocks.horizon, k))
        for col in shocks.frame.columns:
            if col in SHOCKS:
                eps[:, SHOCKS.index(col)] = shocks.frame[col].to_numpy()

        y = np.zeros((shocks.horizon + 1, n))  # y[0] = steady state (0 in deviations)
        for t in range(1, shocks.horizon + 1):
            y[t] = P @ y[t - 1] + Q @ eps[t - 1]

        # Observable path via the augmented-state measurement equation.
        Z, d, obs_names = measurement(self.config)
        obs = np.empty((shocks.horizon, len(obs_names)))
        for t in range(1, shocks.horizon + 1):
            s_t = np.concatenate([y[t], y[t - 1]])
            obs[t - 1] = Z @ s_t + d

        rows: list[dict] = []
        for t in range(1, shocks.horizon + 1):
            for j, v in enumerate(VARS):
                rows.append({"variable": v, "horizon": t, "point": float(y[t, j]),
                             "lower": np.nan, "upper": np.nan})
            for j, ov in enumerate(obs_names):
                rows.append({"variable": ov, "horizon": t, "point": float(obs[t - 1, j]),
                             "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows), vintage=None)

    def invert(self, observables: object) -> object:
        """Back-solve a structural-shock sequence from pinned observable targets.

        `observables` is a `macrobot.scenarios.ObservablePath`; columns may be any
        subset of `OBSERVABLES`, or the CCAR scenario aliases (`gdp_growth`,
        `inflation`, `ffr`). NaN cells are treated as unpinned. The shock path
        is the minimum-norm least-squares solution to the linear system

            target[t] - d - Z·T_aug^t·s_0 = Σ_{s=1..t} Z·T_aug^{t-s}·R_aug · ε_s

        with `T_aug = [[P,0],[I,0]]`, `R_aug = [[Q],[0]]`. We start from s_0 = 0
        (steady state). For T quarters and 7 shocks the system is 7T-by-7T at
        most; for a typical CCAR scenario pinning 3 observables over 8 quarters it
        is 24×56 (under-determined) — `np.linalg.lstsq` returns the min-norm fit.
        """
        from macrobot.scenarios.base import ObservablePath, ShockSequence
        from macrobot.scenarios.ccar import CCAR_TO_SW

        if not isinstance(observables, ObservablePath):
            raise TypeError(
                f"SW.invert expects ObservablePath, got {type(observables).__name__}"
            )
        if self._state is None:
            self.solve()

        # Accept scenario-space aliases (gdp_growth → dy, inflation → pinfobs,
        # ffr → robs) so a CCAR ObservablePath can be passed directly. Columns
        # this model cannot map (e.g. yields, BBB OAS) are dropped silently, but
        # zero mappable columns is an error — silently returning all-zero shocks
        # makes a stress path look like "no stress".
        frame = observables.frame.rename(columns=CCAR_TO_SW)
        Z_full, d_full, all_obs = measurement(self.config)
        sw_cols = [c for c in frame.columns if c in all_obs]
        if not sw_cols:
            raise ValueError(
                "SW.invert: no mappable observable columns in "
                f"{list(observables.frame.columns)}; expected a subset of "
                f"{all_obs} or CCAR aliases {sorted(CCAR_TO_SW)}"
            )
        col_idx = [all_obs.index(c) for c in sw_cols]
        Z_sub = Z_full[col_idx, :]
        d_sub = d_full[col_idx]

        n, k = len(VARS), len(SHOCKS)
        T_aug = np.zeros((2 * n, 2 * n))
        T_aug[:n, :n] = self.state.P
        T_aug[n:, :n] = np.eye(n)
        R_aug = np.zeros((2 * n, k))
        R_aug[:n, :] = self.state.Q

        H = observables.horizon
        n_obs = len(sw_cols)

        # impact_for_lag[l] = Z_sub · T_aug^l · R_aug  (effect on obs of a shock l steps back)
        impact: list[np.ndarray] = []
        T_pow = np.eye(2 * n)
        for _ in range(H):
            impact.append(Z_sub @ T_pow @ R_aug)
            T_pow = T_aug @ T_pow

        # Block-lower-Toeplitz system: stack rows by step, columns by shock-step.
        G = np.zeros((H * n_obs, H * k))
        for t in range(H):
            for s in range(t + 1):
                G[t * n_obs : (t + 1) * n_obs, s * k : (s + 1) * k] = impact[t - s]

        # Target minus measurement constants; mask out NaN (unpinned) cells.
        target = frame[sw_cols].to_numpy() - d_sub
        target_vec = target.reshape(-1)
        pinned = ~np.isnan(target_vec)
        eps_vec, *_ = np.linalg.lstsq(G[pinned], target_vec[pinned], rcond=None)
        eps = eps_vec.reshape(H, k)

        return ShockSequence(frame=pd.DataFrame(
            eps,
            index=pd.RangeIndex(1, H + 1, name="step"),
            columns=list(SHOCKS),
        ))

    def reproduce(self) -> ReproReport:
        """Canonical monetary-shock signs: a contractionary monetary shock lowers output and
        inflation. `achieved` = 1.0 if signs are correct (and the model is determinate)."""
        if self._state is None:
            self.solve()
        m = self.irf("em", horizon=20)
        ok = (self.state.determinate and m["y"].iloc[0] < 0 and m["pinf"].iloc[0] < 0
              and m["r"].iloc[0] > 0)
        return ReproReport(target="monetary-shock IRF signs + determinacy",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.5)
