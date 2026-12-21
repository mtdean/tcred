#!/usr/bin/env python
"""Write data/forecasts/scenario_paths_for_corpcredit.json (macro scenario paths for corp-credit's
loss engine; see src/macrobot/reporting/scenario_export.py). corp-credit reads it with
`corpcredit macro-scenarios`.

    python scripts/export_scenarios_for_corpcredit.py [--year 2026]
"""
from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--year", type=int, default=2026)
    args = p.parse_args(argv)
    from macrobot.reporting.scenario_export import export

    print(export(year=args.year))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
