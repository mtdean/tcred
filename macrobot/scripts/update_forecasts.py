#!/usr/bin/env python
"""Run all live models, append vintage-stamped forecasts to the store, export to TCRED.

Needs network + `FRED_API_KEY`. This is the command to schedule (daily/weekly).

    python scripts/update_forecasts.py                 # all live models, 12m horizon
    python scripts/update_forecasts.py --models acm_term_structure --horizon 24
    python scripts/update_forecasts.py --start 1990-01-01
"""
from __future__ import annotations

import argparse
import sys
from datetime import date


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models", nargs="*", default=None, help="model_ids to run (default all)")
    p.add_argument("--horizon", type=int, default=12)
    p.add_argument("--start", type=lambda s: date.fromisoformat(s), default=None)
    args = p.parse_args(argv)

    from macrobot.forecasts.update import update_forecasts

    fetch_kw = {"start": args.start} if args.start else {}
    summary = update_forecasts(model_ids=args.models, horizon=args.horizon, **fetch_kw)
    print(summary)
    return 0 if summary.ran else 1


if __name__ == "__main__":
    sys.exit(main())
