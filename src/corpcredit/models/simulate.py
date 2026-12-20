"""Loan-level portfolio Monte Carlo.

One latent variable per borrower-month: A = √ρ·C + √(1−ρ)·ε, C = (w_m·M_t + w_ind·F_ind,t + w_grp·G_grp,t)/‖w‖.
Default when A < Φ⁻¹(h_t) (h_t = monthly hazard from the loan's cohort curve), so a deterministic M path is the
Vasicek PIT conditioning and a stochastic M reproduces the TTC curves. Survivors migrate on the same latent draw
through CreditMetrics thresholds of the monthly generator (default column removed). Facilities of one borrower
share ε, so they default together. Each default is HARD with probability p_hard (middle market: PIK_SPLIT; else 1) or SOFT
(bad PIK that never turns hard; LGD × soft_severity) — the default rate is the broad definition, hard defaults the strict one. EAD = funded (+PIK accretion, −amortisation) + CCF × undrawn. LGD from a
mixture (near-full recovery with prob p_full, else Beta(mean, sd)) whose mean moves with the systematic factor
(Frye-Jacobs-style, k·sd per unit of −M). Recovery is paid `lag` months after default. Prepayment hazard = CPR
× incentive(loan spread − market spread of current rating), par plus call premium inside the call window.
Mark-to-market: price = 100 − D_spread × (market spread(rating) − loan spread) in points, D capped at 3 years.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import beta as beta_dist, norm

from . import migration as mig
from .params import K, LETTERS, SPREAD_DURATION_CAP, ParameterSet
from .scenarios import Scenario
from .tape import Tape


@dataclass
class SimResult:
    tape: Tape
    scenario: Scenario
    months: int
    sims: int
    cf: np.ndarray            # (S, T+lag) aggregate net cash flow per path per month (coupon + fees + principal + recoveries)
    cf_interest: np.ndarray   # (S, T+lag)
    cf_principal: np.ndarray  # (S, T+lag) scheduled + prepaid principal + call premia
    cf_recovery: np.ndarray   # (S, T+lag)
    loss: np.ndarray          # (S, n) loss = EAD × LGD per loan per path (undiscounted)
    ead_at_default: np.ndarray  # (S, n)
    default_month: np.ndarray   # (S, n) int16, -1 = no default in horizon
    prepay_month: np.ndarray    # (S, n) int16, -1 = none
    mtm: np.ndarray           # (S, T) portfolio market value of performing loans (+ cash collected is tracked in cf)
    balance: np.ndarray       # (S, T) performing funded balance
    rating_hist: np.ndarray   # (S, T, K) count of loans by letter state (performing) — for migration charts
    systematic: np.ndarray    # (S, T)
    initial_value: float
    inputs: dict
    weights: np.ndarray | None = None   # (S,) importance-sampling weights (mean 1); None = equal
    default_kind: np.ndarray | None = None  # (S, n) int8: 0 none, 1 hard default, 2 soft default (bad PIK that never turns hard)


def _industry_codes(L: pd.DataFrame) -> np.ndarray:
    return pd.factorize(L["industry"].fillna("unknown"))[0]


def simulate(tape: Tape, params: ParameterSet, scenario: Scenario, sims: int = 2000, seed: int = 7,
             horizon_months: int | None = None, w_market: float = 0.95, w_industry: float = 0.25, w_group: float = 0.2,
             t_copula_df: float | None = None, prepay_incentive_k: float = 0.6, is_shift: float = 0.0) -> SimResult:
    """`is_shift` > 0 enables Glasserman-Li style importance sampling on the systematic factor: the stochastic market factor is
    drawn from N(-is_shift, 1) each month (persistence preserved) and each path carries the likelihood-ratio weight of its
    innovations, so tail quantiles (99.9 %) are estimated with far fewer paths. Only meaningful for stochastic scenarios."""
    L = tape.loans.reset_index(drop=True)
    n = len(L)
    T = int(horizon_months or min(int(L["term_months"].max()), 120))
    rng = np.random.default_rng(seed)
    inp = params.loan_inputs(L, T)
    haz = inp["hazard"]                        # (n, T)
    rho = inp["rho"]; sq_r = np.sqrt(rho); sq_1r = np.sqrt(1 - rho)
    lag = inp["recovery_lag"].astype(int); Tlag = T + int(lag.max()) + 1
    borrower = pd.factorize(L["borrower"])[0]; nb = borrower.max() + 1
    group = pd.factorize(L["borrower_group"])[0]; ng = group.max() + 1
    ind = _industry_codes(L); ni = ind.max() + 1
    wnorm = np.sqrt(w_market ** 2 + w_industry ** 2 + w_group ** 2)

    # generator & thresholds for migration conditional on survival
    Pm = mig.generator(params.Q_annual)
    Pm_surv = Pm[:-1, :-1] / Pm[:-1, :-1].sum(axis=1, keepdims=True)   # (K-1, K-1)
    cuts = mig.thresholds(Pm_surv)                                     # (K-1, K)

    M = scenario.systematic(T, sims, rng)                              # (S, T)
    weights = None
    if is_shift and scenario.z_path is None:
        # Shift the first K months' innovations so the systematic mean sits at -is_shift for the first two years and then
        # decays with the AR(1); concentrating the shift keeps the log-likelihood-ratio variance ~ is_shift^2 (a shift on
        # every month multiplies 67 ratios and collapses the effective sample size).
        phi = scenario.ar_phi; k_sh = min(24, T)
        eps = np.zeros_like(M); eps[:, 0] = M[:, 0]
        for t in range(1, T):
            eps[:, t] = (M[:, t] - phi * M[:, t - 1]) / np.sqrt(1 - phi ** 2)
        mu = np.zeros(T); mu[0] = is_shift; mu[1:k_sh] = is_shift * (1 - phi) / np.sqrt(1 - phi ** 2)   # keeps the mean path flat at -shift
        e_shift = eps - mu[None, :]
        Ms = np.zeros_like(M); Ms[:, 0] = e_shift[:, 0]
        for t in range(1, T):
            Ms[:, t] = phi * Ms[:, t - 1] + np.sqrt(1 - phi ** 2) * e_shift[:, t]
        M = Ms
        logw = (mu[None, :] * e_shift + 0.5 * mu[None, :] ** 2).sum(axis=1)   # N(0,1)/N(-mu,1) at the shifted innovations
        weights = np.exp(logw - logw.max()); weights = weights / weights.mean()
    sofr = scenario.sofr_path[:T] if scenario.sofr_path is not None else np.full(T, params.sofr)
    sofr = np.resize(sofr, T)
    spread_mult = np.resize(scenario.spread_mult, T) if scenario.spread_mult is not None else np.ones(T)
    mkt_spread = np.array([params.market_spread_bps[l] for l in LETTERS])  # (K,)

    funded0 = L["funded"].to_numpy(float); undrawn0 = L["undrawn"].to_numpy(float); par0 = L["par"].to_numpy(float)
    spread = L["spread_bps"].to_numpy(float) / 1e4; floor = L["floor_bps"].to_numpy(float) / 1e4
    fixed = L["coupon_fixed"].notna().to_numpy(); fixed_cpn = L["coupon_fixed"].fillna(0).to_numpy(float) / 100
    pik = L["pik_bps"].to_numpy(float) / 1e4; undrawn_fee = L["undrawn_fee_bps"].to_numpy(float) / 1e4
    amort_m = L["amortization_pct_pa"].to_numpy(float) / 100 / 12
    term = L["term_months"].to_numpy(int); non_call = L["non_call_months"].to_numpy(int); call_prem = L["call_premium_points"].to_numpy(float) / 100
    price0 = L["price"].to_numpy(float) / 100
    cpr_m = 1 - (1 - inp["cpr_annual"]) ** (1 / 12)
    lgd_mean, lgd_sd, lgd_pfull, ccf = inp["lgd_mean"], inp["lgd_sd"], inp["lgd_pfull"], inp["ccf"]

    # state arrays (S, n)
    funded = np.tile(funded0, (sims, 1)); undrawn = np.tile(undrawn0, (sims, 1))
    orig_par = np.tile(par0, (sims, 1))
    alive = np.ones((sims, n), bool)
    state = np.tile(inp["state0"], (sims, 1))                        # letter index 0..K-2
    default_month = np.full((sims, n), -1, np.int16); prepay_month = np.full((sims, n), -1, np.int16)
    loss = np.zeros((sims, n)); ead_def = np.zeros((sims, n)); kind = np.zeros((sims, n), np.int8)
    p_hard, soft_sev = inp["p_hard"], inp["soft_severity"]
    cf_int = np.zeros((sims, Tlag)); cf_prin = np.zeros((sims, Tlag)); cf_rec = np.zeros((sims, Tlag))
    mtm = np.zeros((sims, T)); bal = np.zeros((sims, T)); rating_hist = np.zeros((sims, T, K), np.int32)
    t_mix = None
    if t_copula_df:
        t_mix = np.sqrt(t_copula_df / rng.chisquare(t_copula_df, size=(sims, T)))  # common scale per path-month

    for t in range(T):
        # --- latent variable
        F_ind = rng.standard_normal((sims, ni)); G = rng.standard_normal((sims, ng)); eps_b = rng.standard_normal((sims, nb))
        C = (w_market * M[:, t][:, None] + w_industry * F_ind[:, ind] + w_group * G[:, group]) / wnorm
        A = sq_r * C + sq_1r * eps_b[:, borrower]
        if t_mix is not None:
            A = A * t_mix[:, t][:, None]
        # --- coupon accrual on performing loans (paid this month, before events)
        base = np.maximum(sofr[t], floor)
        cpn = np.where(fixed, fixed_cpn, base + spread) / 12
        interest = alive * funded * cpn + alive * undrawn * undrawn_fee / 12
        accrete = alive * funded * pik / 12
        funded = funded + accrete
        cf_int[:, t] += interest.sum(axis=1)
        # --- default
        h = haz[:, t][None, :]
        z_def = norm.ppf(np.clip(h, 1e-9, 1 - 1e-9))
        dflt = alive & (A < z_def)
        if dflt.any():
            ead = funded + ccf[None, :] * undrawn
            # LGD: mixture; systematic shift via -M (bad times => higher LGD)
            shift = params.lgd_k * lgd_sd[None, :] * (-M[:, t][:, None]) + scenario.lgd_shift
            m = np.clip(lgd_mean[None, :] + shift, 0.02, 0.98)
            v = np.minimum(lgd_sd[None, :] ** 2, m * (1 - m) * 0.95)
            k = m * (1 - m) / v - 1
            a, b = np.maximum(m * k, 0.05), np.maximum((1 - m) * k, 0.05)
            u = rng.random((sims, n))
            lgd_draw = beta_dist.ppf(np.clip(u, 1e-6, 1 - 1e-6), a, b)
            full = rng.random((sims, n)) < lgd_pfull[None, :]
            lgd_draw = np.where(full, rng.uniform(0.0, 0.05, (sims, n)), lgd_draw)
            hard = rng.random((sims, n)) < p_hard[None, :]
            lgd_draw = np.where(hard, lgd_draw, lgd_draw * soft_sev[None, :])
            kind = np.where(dflt, np.where(hard, 1, 2), kind).astype(np.int8)
            l = ead * lgd_draw
            loss = np.where(dflt, l, loss); ead_def = np.where(dflt, ead, ead_def)
            default_month = np.where(dflt, t, default_month)
            # recovery cash at t + lag
            rec = ead * (1 - lgd_draw) * dflt
            for lg in np.unique(lag):
                sel = lag == lg
                if sel.any():
                    cf_rec[:, t + lg] += rec[:, sel].sum(axis=1)
            alive &= ~dflt
            funded = np.where(dflt, 0.0, funded); undrawn = np.where(dflt, 0.0, undrawn)
        # --- migration of survivors on the same latent draw
        new_state = mig.state_from_latent(A.ravel(), state.ravel(), cuts).reshape(sims, n)
        state = np.where(alive, new_state, state)
        # --- scheduled amortisation and maturity
        sched = np.minimum(funded, orig_par * amort_m[None, :]) * alive
        matured = alive & (term[None, :] == t + 1)
        prin = sched + np.where(matured, funded - sched, 0.0)
        funded = funded - prin
        cf_prin[:, t] += prin.sum(axis=1)
        alive &= ~matured
        # --- prepayment (after non-call), incentive from spread vs market for the current rating
        mk = mkt_spread[np.clip(state, 0, K - 1)] * spread_mult[t] / 1e4      # (S, n)
        incentive = np.clip((spread[None, :] - mk) / 0.01, -3, 5)             # in 100bp units
        p_pre = np.clip(cpr_m[None, :] * (1 + prepay_incentive_k * incentive), 0, 0.6)
        can = alive & (t + 1 > non_call[None, :])
        u_pre = rng.random((sims, nb))[:, borrower]             # refinancing is a borrower event: all facilities go together
        pre = can & (u_pre < p_pre)
        if pre.any():
            prem = np.where(t + 1 <= non_call[None, :] + 12, call_prem[None, :], 0.0)
            cf_prin[:, t] += (funded * (1 + prem) * pre).sum(axis=1)
            prepay_month = np.where(pre, t, prepay_month)
            funded = np.where(pre, 0.0, funded); undrawn = np.where(pre, 0.0, undrawn)
            alive &= ~pre
        # --- marks and balances
        rem_years = np.clip((term[None, :] - (t + 1)) / 12, 0, None)
        D = np.minimum(rem_years, SPREAD_DURATION_CAP)
        px = 1 - D * (mk - spread[None, :])
        mtm[:, t] = (alive * funded * np.clip(px, 0.2, 1.1)).sum(axis=1)
        bal[:, t] = (alive * funded).sum(axis=1)
        for k_ in range(K - 1):
            rating_hist[:, t, k_] = (alive & (state == k_)).sum(axis=1)
        rating_hist[:, t, K - 1] = (default_month >= 0).sum(axis=1)

    cf = cf_int + cf_prin + cf_rec
    init_val = float((funded0 * price0).sum())
    return SimResult(tape=tape, scenario=scenario, months=T, sims=sims, cf=cf, cf_interest=cf_int, cf_principal=cf_prin, cf_recovery=cf_rec,
                     loss=loss, ead_at_default=ead_def, default_month=default_month, prepay_month=prepay_month, mtm=mtm, balance=bal,
                     rating_hist=rating_hist, systematic=M, initial_value=init_val, inputs=inp, weights=weights, default_kind=kind)
