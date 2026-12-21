#!/usr/bin/env python
"""Run a CCAR-style stress scenario through SW → ACM → EBP and write artifacts.

Loads the requested scenario (a live Fed CCAR CSV by default, the synthetic
SA-2026 analog as a no-network fallback, or a user-authored YAML), fits the
three priority models from FRED (SW solves at the calibrated posterior means;
ACM and EBP need network + `FRED_API_KEY`), runs `run_ccar_scenario`, and writes
`data/forecasts/scenario_{name}.csv` plus a 2×2 PNG chart.

Examples:
    python scripts/run_scenario.py                                  # SA 2026 (Fed)
    python scripts/run_scenario.py --scenario baseline              # Fed baseline 2026
    python scripts/run_scenario.py --scenario severely_adverse --year 2025
    python scripts/run_scenario.py --synthetic                      # no-network synthetic
    python scripts/run_scenario.py --from-yaml scenarios/examples/custom_credit_stress.yaml
"""
from __future__ import annotations

import argparse
import sys
from datetime import date


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenario", default="severely_adverse",
                   choices=("baseline", "severely_adverse", "adverse"),
                   help="Fed CCAR scenario to load (default: severely_adverse).")
    p.add_argument("--year", type=int, default=2026,
                   help="CCAR cycle year (default: 2026).")
    p.add_argument("--synthetic", action="store_true",
                   help="Skip the live Fed ingest and use the synthetic SA-2026 analog.")
    p.add_argument("--from-yaml", dest="from_yaml", default=None,
                   help="Path to a custom YAML scenario "
                        "(see scenarios/examples/custom_credit_stress.yaml).")
    p.add_argument("--start", type=lambda s: date.fromisoformat(s),
                   default=date(1990, 1, 1),
                   help="Start date for ACM FRED fetch (default: 1990-01-01).")
    p.add_argument("--out-dir", default="data/forecasts",
                   help="Directory for the CSV/PNG outputs.")
    args = p.parse_args(argv)

    from macrobot.forecasts.store import ForecastStore
    from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel
    from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
    from macrobot.models.term_structure.acm import ACMConfig, ACMModel
    from macrobot.scenarios import (
        ccar_severely_adverse_2026_analog,
        load_fed_ccar,
        print_assumptions,
        run_ccar_scenario,
        scenario_from_yaml,
    )
    from macrobot.scenarios.report import scenario_to_csv_and_png

    print("Fitting SW (calibrated, no data fit) ...")
    sw = SmetsWoutersModel()
    sw.solve()

    print(f"Fitting ACM from FRED CMT curve, {args.start} → today ...")
    acm = ACMModel.from_fred(
        ACMConfig(n_factors=5, max_maturity=120,
                  report_maturities=(3, 12, 60, 120)),
        start=args.start,
    )

    print("Fitting EBP probit from Fed EBP CSV + FRED controls ...")
    ebp = ExcessBondPremiumModel(EBPConfig(recession_horizon_m=12)).from_fred()

    if args.from_yaml:
        print(f"\nLoading YAML scenario: {args.from_yaml}")
        scenario = scenario_from_yaml(args.from_yaml)
    elif args.synthetic:
        scenario = ccar_severely_adverse_2026_analog()
        print(f"\nLoading synthetic scenario: {scenario.name}")
    else:
        print(f"\nLoading Fed CCAR scenario: {args.scenario} ({args.year}) ...")
        scenario = load_fed_ccar(args.scenario, year=args.year)

    print()
    print_assumptions(scenario)

    print("\nRunning SW → ACM → EBP ...")
    store = ForecastStore()
    result = run_ccar_scenario(scenario, sw=sw, acm=acm, ebp=ebp, store=store)
    print(f"Persisted scenario forecasts to {store.path}")

    paths = scenario_to_csv_and_png(result, sw, acm, ebp, out_dir=args.out_dir)
    print(f"\nWrote {paths['csv']}")
    if "png" in paths:
        print(f"Wrote {paths['png']}")

    # Print a compact headline table to stdout.
    from macrobot.scenarios.report import scenario_summary

    summary = scenario_summary(result, sw, acm, ebp)
    headline = summary[
        ["gdp_growth_q", "inflation_q", "ffr_q", "y_3m", "y_120m",
         "tp_120m", "ebp", f"recession_prob_{ebp._require_fit().horizon}m"]
    ].round(3)
    print(f"\n=== {scenario.name} — headline path ===")
    print(headline.to_string())

    return 0


if __name__ == "__main__":
    sys.exit(main())
