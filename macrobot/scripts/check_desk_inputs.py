#!/usr/bin/env python
"""Check the desk's private ABF inputs before the next refresh picks them up.

Reads `data/desk/private/abf_spreads.csv` and `data/desk/private/abf_deals.csv`
(formats in `macrobot/synthesis/desk_inputs.py`) and prints every problem found:
malformed rows, unknown asset classes or ratings, deals that disagree across rows,
marks with no matching tranche, and desk tranches with no mark. Then it prints
the deals and marks that will be used. Exit status 1 if there are problems.

    python scripts/check_desk_inputs.py [--dir PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    from macrobot.config import SETTINGS
    from macrobot.synthesis.desk_inputs import (
        DEALS_FILE,
        SPREADS_FILE,
        check_desk_inputs,
        load_desk_deals,
    )

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--dir", type=Path, default=SETTINGS.desk_private_dir)
    args = ap.parse_args()
    d: Path = args.dir
    print(f"desk dir: {d}")
    for name in (DEALS_FILE, SPREADS_FILE):
        print(f"  {name}: {'found' if (d / name).exists() else 'not present'}")

    problems = check_desk_inputs(d)
    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1

    deals = load_desk_deals(d)
    print(f"\nOK. {len(deals)} desk deal(s):")
    for s in deals:
        ratings = ", ".join(f"{t.rating} {t.multiple:g}x" for t in s.tranches)
        print(f"  {s.key:28s} {s.kind:13s} {s.asset_class:10s} {ratings}")
    if (d / SPREADS_FILE).exists():
        from macrobot.synthesis.abf_playbook import load_spreads

        marks = load_spreads(d / SPREADS_FILE)
        print(f"{len(marks)} private mark(s), as of "
              f"{max((m.as_of for m in marks), default='?')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
