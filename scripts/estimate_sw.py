#!/usr/bin/env python
"""Bayesian estimation of Smets-Wouters (2007) on US data (runs on your machine).

Needs network + `FRED_API_KEY`. Assembles the 7 SW observables from FRED, then runs a
random-walk Metropolis sampler over the deep parameters using the Kalman likelihood +
SW2007 priors. Full posterior reproduction needs long chains; use `--quick` to smoke-test
the pipeline first.

Observables follow the SW2007 data appendix (Section II.B): per-capita growth of real
GDP/consumption/investment, growth of the real wage (nominal compensation per hour
deflated by the GDP deflator), per-capita log hours (demeaned), GDP-deflator inflation,
and the quarterly federal funds rate. Default sample is 1966:Q1–2004:Q4, matching the
published estimation window.

    python scripts/estimate_sw.py --quick
    python scripts/estimate_sw.py --start 1966-01-01 --end 2004-12-31 --iters 50000
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd

# Parameters we estimate. Matches SW2007 Table 1A/1B (36 deep parameters): structural
# frictions, Taylor rule, shock persistences/MA roots, shock SDs, and the 5 steady-state /
# trend constants. The constants matter because the data's actual means on current FRED
# vintages drift from SW's 2007 vintage — without estimating them, the Kalman filter is
# fed level-mismatched residuals that the chain absorbs by inflating shock SDs.
ESTIMATED = [
    "csadjcost", "csigma", "chabb", "cprobw", "csigl", "cprobp", "cindw", "cindp",
    "czcap", "cfc", "crpi", "crr", "cry", "crdy",
    "constepinf", "constebeta", "constelab", "ctrend", "calfa",
    "crhoa", "crhob", "crhog", "crhoqs", "crhoms", "crhopinf", "crhow", "cmap", "cmaw", "cgy",
    "sig_ea", "sig_eb", "sig_eg", "sig_eqs", "sig_em", "sig_epinf", "sig_ew",
]


def assemble_observables(start: date | None, end: date | None = None) -> pd.DataFrame:
    """Build the 7 SW observables from FRED, quarterly. Follows SW2007 data appendix:

    - real GDP / consumption: 100·Δlog of the per-capita series
    - real fixed investment: 100·Δlog(FPI / GDPDEF) per capita — SW2007 uses **real
      fixed** private investment, not the broader real gross domestic investment
      (`GPDIC1`) which includes inventory swings and is roughly 2× as volatile on this
      sample. Using GPDIC1 inflates the investment-specific (`sig_eqs`) and risk-premium
      (`sig_eb`) shock SDs in the posterior because the model has to absorb the extra
      inventory-driven movement.
    - real wage growth: 100·Δlog(COMPNFB / GDPDEF) — nominal compensation per hour in
      the nonfarm business sector deflated by the GDP deflator (SW2007 §II.B)
    - inflation: 100·Δlog(GDPDEF) (quarterly %)
    - federal funds rate: quarterly % (annualized FFR / 4)
    - hours: 100·log(HOANBS / pop), demeaned (treated as a stationary variable in SW2007;
      the model's `constelab` constant absorbs any small residual mean)
    """
    from macrobot.data.fred import FredSource

    ids = ["GDPC1", "PCECC96", "FPI", "COMPNFB", "GDPDEF", "FEDFUNDS",
           "HOANBS", "CNP16OV"]
    fred = FredSource()
    fetch: dict[str, object] = {}
    if start is not None:
        fetch["start"] = start
    if end is not None:
        fetch["end"] = end
    raw = fred.get_panel(ids, **fetch).frame.resample("QE").last()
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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    # Default sample = SW2007's published estimation window. Override with --start / --end
    # to extend through later vintages (e.g. --end none to use everything).
    p.add_argument("--start", type=lambda s: date.fromisoformat(s),
                   default=date(1966, 1, 1))
    p.add_argument("--end", type=lambda s: date.fromisoformat(s),
                   default=date(2004, 12, 31))
    p.add_argument("--iters", type=int, default=20000)
    p.add_argument("--quick", action="store_true", help="500 iters, pipeline smoke test")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args(argv)

    from macrobot.estimation import log_prior, rwmh
    from macrobot.models.dsge.smets_wouters import (
        SW_PRIORS, SmetsWoutersModel, SmetsWoutersParams,
    )

    data = assemble_observables(args.start, args.end)
    print(f"Assembled {len(data)} quarters of observables "
          f"({data.index.min().date()} → {data.index.max().date()}): {list(data.columns)}")

    x0 = np.array([getattr(SmetsWoutersParams(), k) for k in ESTIMATED])

    def log_post(x: np.ndarray) -> float:
        kw = dict(zip(ESTIMATED, x))
        params = replace(SmetsWoutersParams(), **kw)
        lp = 0.0
        for k, v in kw.items():
            dist, mean, std = SW_PRIORS[k]
            lp += log_prior(v, dist, mean, std)
            if not np.isfinite(lp):
                return -np.inf
        model = SmetsWoutersModel(params)
        state = model.solve()
        if not state.determinate:
            return -np.inf
        try:
            ll = model.loglik(data)
        except Exception:
            return -np.inf
        return lp + ll if np.isfinite(ll) else -np.inf

    print(f"log-posterior at SW posterior means: {log_post(x0):.1f}")

    # Two-stage adaptive RWMH (Roberts-Rosenthal): a short pilot at a small diagonal
    # proposal produces an empirical posterior covariance; the main chain uses that as
    # the proposal (scaled by 2.38²/d, the asymptotically optimal scaling for Gaussian
    # targets). For a 36-d posterior this gets accept rate near the 0.23 target and
    # mixes far better than a fixed diagonal proposal.
    prior_sd = np.array([SW_PRIORS[k][2] for k in ESTIMATED])
    d = len(ESTIMATED)
    n_iter = 500 if args.quick else args.iters

    pilot_iter = min(2000, max(500, n_iter // 5))
    pilot_cov = np.diag((0.02 * prior_sd) ** 2)
    print(f"\nPilot RWMH: {pilot_iter} iters at scale 0.02·prior_sd ...")
    pilot_chain, pilot_acc = rwmh(log_post, x0, pilot_cov, n_iter=pilot_iter, seed=args.seed)
    print(f"  pilot acceptance: {pilot_acc:.1%}")

    pilot_post = pilot_chain[pilot_iter // 2:]
    emp_cov = np.cov(pilot_post, rowvar=False)
    # Blend with the diagonal pilot to keep PD even with low pilot mixing.
    blend = 0.7
    main_cov = blend * (2.38 ** 2 / d) * emp_cov + (1 - blend) * pilot_cov
    # Symmetrize and add a tiny ridge for numerical PD.
    main_cov = 0.5 * (main_cov + main_cov.T) + 1e-10 * np.eye(d)
    x_main = pilot_post[-1]

    print(f"\nMain RWMH: {n_iter} iters with adaptive proposal ...")
    chain, acc = rwmh(log_post, x_main, main_cov, n_iter=n_iter, seed=args.seed + 1)
    print(f"  main acceptance: {acc:.1%}")

    burn = n_iter // 2
    post = chain[burn:]
    means = post.mean(axis=0)
    sds = post.std(axis=0)

    # Side-by-side comparison vs SW2007 Table 1A/1B published posterior means.
    print("\n  param            ours_mean   ours_sd     sw_pub      diff")
    print("  " + "-" * 63)
    for k, mu, sig in zip(ESTIMATED, means, sds, strict=True):
        sw = SW2007_PUBLISHED.get(k, float("nan"))
        diff = mu - sw if not np.isnan(sw) else float("nan")
        sw_str = f"{sw:8.3f}" if not np.isnan(sw) else "     n/a"
        diff_str = f"{diff:+7.3f}" if not np.isnan(diff) else "   n/a"
        print(f"  {k:14s}  {mu:8.4f}   {sig:.4f}   {sw_str}   {diff_str}")

    diffs = np.array([means[i] - SW2007_PUBLISHED.get(k, np.nan) for i, k in enumerate(ESTIMATED)])
    valid = np.isfinite(diffs)
    print(f"\n  mean |diff|: {np.nanmean(np.abs(diffs[valid])):.3f},  "
          f"max |diff|: {np.nanmax(np.abs(diffs[valid])):.3f}")

    out = pd.DataFrame(chain, columns=ESTIMATED)
    out.to_csv("data/forecasts/sw_chain.csv", index=False)
    print("\nWrote data/forecasts/sw_chain.csv")
    return 0


# SW2007 Table 1A (structural) + 1B (shocks) posterior means, full sample 1966:Q1–2004:Q4.
# Reference: Smets & Wouters (2007), AER 97(3), Tables 1A and 1B, pp. 593-595.
SW2007_PUBLISHED: dict[str, float] = {
    # 1A — structural
    "csadjcost": 5.74, "csigma": 1.38, "chabb": 0.71, "cprobw": 0.70,
    "csigl": 1.83, "cprobp": 0.66, "cindw": 0.58, "cindp": 0.24,
    "czcap": 0.54, "cfc": 1.60, "crpi": 2.04, "crr": 0.81, "cry": 0.08,
    "crdy": 0.22,
    "constepinf": 0.78, "constebeta": 0.16, "constelab": 0.53,
    "ctrend": 0.43, "calfa": 0.19,
    # 1B — shock processes
    "crhoa": 0.95, "crhob": 0.18, "crhog": 0.97, "crhoqs": 0.71,
    "crhoms": 0.15, "crhopinf": 0.90, "crhow": 0.97,
    "cmap": 0.74, "cmaw": 0.88, "cgy": 0.52,
    "sig_ea": 0.45, "sig_eb": 0.24, "sig_eg": 0.52, "sig_eqs": 0.45,
    "sig_em": 0.24, "sig_epinf": 0.14, "sig_ew": 0.24,
}


if __name__ == "__main__":
    sys.exit(main())
