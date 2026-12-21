#!/usr/bin/env python
"""Run the pseudo-real-time backtests and persist accuracy metrics.

Needs network + FRED_API_KEY. Writes `data/forecasts/backtest_metrics.csv`,
which `run_synthesis.py` picks up to weight the forecast ensemble by
inverse MSE (models that have forecast better get more say).

    python scripts/backtest.py                  # default windows
    python scripts/backtest.py --quarters 16 --months 24
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--quarters", type=int, default=12,
                   help="GDP-nowcast evaluation quarters")
    p.add_argument("--months", type=int, default=18,
                   help="10y-yield evaluation origins (monthly)")
    p.add_argument("--out", default="data/forecasts/backtest_metrics.csv")
    p.add_argument("--no-vintage", action="store_true",
                   help="Use final-vintage truncation (pseudo real-time) instead "
                        "of ALFRED as-known-at snapshots for the GDP backtest")
    args = p.parse_args(argv)

    import pandas as pd

    from macrobot.backtest import (
        CALIBRATION_COLUMNS,
        backtest_consumer_credit,
        backtest_core_pce,
        backtest_credit_spread,
        backtest_default_cycle,
        backtest_funding_stress,
        backtest_gdp_nowcast,
        backtest_inflation_nowcast,
        backtest_policy_path,
        backtest_rates_vol,
        backtest_unemployment,
        backtest_y10,
        common_sample_metrics,
        density_calibration,
    )

    vintage = not args.no_vintage
    design = "pseudo" if args.no_vintage else "vintage (ALFRED as-known-at)"
    print(f"GDP nowcast backtest over last {args.quarters} quarters [{design}] …")
    gdp, gdp_d = backtest_gdp_nowcast(args.quarters, vintage=vintage, return_details=True)
    print(gdp.round(4).to_string(index=False))

    print(f"\nInflation nowcast backtest [{design}] …")
    infl, infl_d = backtest_inflation_nowcast(args.quarters, vintage=vintage, return_details=True)
    print(infl.round(4).to_string(index=False))

    print(f"\nUnemployment nowcast backtest [{design}] …")
    unemp, unemp_d = backtest_unemployment(args.quarters, vintage=vintage, return_details=True)
    print(unemp.round(4).to_string(index=False))

    print(f"\n10y yield 12m-ahead backtest over {args.months} monthly origins …")
    y10, y10_d = backtest_y10(args.months, return_details=True)
    print(y10.round(4).to_string(index=False))

    # Credit models: does each beat the naive bar (random walk / persistence)?
    # NOTE: these refit through each origin, so they need history *before* the
    # origin. Daily FRED series can be capped (some environments return only the
    # most recent ~3y), which starves the truncated fits — results with too few
    # common origins are underpowered and excluded from the persisted metrics.
    MIN_CREDIT_N = 6
    print(f"\nCredit-spread 12m-ahead backtest over {args.months} monthly origins …")
    cspr = backtest_credit_spread(args.months)
    print(cspr.round(4).to_string(index=False))

    print(f"\nDefault-cycle 4q-ahead backtest over {args.quarters} quarterly origins …")
    dcyc = backtest_default_cycle(args.quarters, vintage=vintage)
    print(dcyc.round(4).to_string(index=False))

    print("\nConsumer credit (card charge-off) 4q-ahead backtest over 24 origins …")
    ccyc = backtest_consumer_credit(24)
    print(ccyc.round(4).to_string(index=False))

    print("\nCore PCE next-4q (components vs Atkeson-Ohanian) over 24 origins …")
    cpce = backtest_core_pce(24, vintage=vintage)
    print(cpce.round(4).to_string(index=False))

    print("\nPolicy rate 12m-ahead (bias-corrected market path vs no-change) …")
    ppol = backtest_policy_path((4,))
    print(ppol.round(4).to_string(index=False))

    print(f"\nFunding-stress 12m-ahead backtest over {args.months} monthly origins …")
    fund = backtest_funding_stress(args.months)
    print(fund.round(4).to_string(index=False))

    print("\nRates-vol 1m-ahead backtest (GARCH vs trailing realized vol) …")
    rvol = backtest_rates_vol(24, horizon_m=1)
    print(rvol.round(4).to_string(index=False))

    credit = pd.concat([cspr, dcyc, ccyc, cpce, ppol, fund, rvol], ignore_index=True)
    underpowered = credit[credit["n"] < MIN_CREDIT_N]
    if not underpowered.empty:
        bad = sorted(set(underpowered["concept"]))
        print(f"\n⚠ underpowered (n < {MIN_CREDIT_N}, excluded from {args.out}): {bad}")
        print("  likely capped daily-series history in this environment; re-run "
              "where FRED returns full history.")
    credit = credit[credit["n"] >= MIN_CREDIT_N]

    # Weights must compare like-for-like: replace member rows with common-origin
    # metrics (a model that failed the wild quarters must not be scored only on
    # the calm ones). Benchmarks keep their full-sample rows for reference.
    design_tag = "vintage" if vintage else "pseudo"
    raw = pd.concat([gdp, infl, unemp, y10], ignore_index=True)
    common = pd.concat([
        common_sample_metrics(d, concept=c, horizon_m=h, design=design_tag)
        for c, d, h in [("gdp_growth", gdp_d, 0), ("inflation", infl_d, 0),
                        ("unemployment", unemp_d, 0), ("ust_10y", y10_d, 12)]
    ], ignore_index=True)
    keep_raw = raw[~raw.apply(
        lambda r: (r["concept"], r["model_id"]) in
        set(zip(common["concept"], common["model_id"], strict=True)), axis=1)]
    # Credit-model metrics are single-member concepts (no ensemble weighting);
    # keep the adequately-powered rows alongside for reference / future use.
    metrics = pd.concat([keep_raw, common, credit], ignore_index=True)
    print("\nCommon-origin member metrics (used for ensemble weights):")
    print(common.round(4).to_string(index=False))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(out, index=False)
    print(f"\nWrote {out}")

    # Density scoring: how honest are the ensemble's disagreement bands?
    design = "vintage" if vintage else "pseudo"
    calib_rows = [
        density_calibration(d, concept=c, metrics=metrics, design=design)
        for c, d in [("gdp_growth", gdp_d), ("inflation", infl_d),
                     ("unemployment", unemp_d), ("ust_10y", y10_d)]
    ]
    calib = pd.DataFrame(calib_rows, columns=CALIBRATION_COLUMNS)
    print("\nBand calibration (coverage of ±1sd; k* = multiplier for true 68%):")
    print(calib.round(4).to_string(index=False))
    calib_path = out.parent / "band_calibration.csv"
    calib.to_csv(calib_path, index=False)
    print(f"\nWrote {calib_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
