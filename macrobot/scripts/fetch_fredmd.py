#!/usr/bin/env python
"""Download FRED-MD / FRED-QD vintage files into the local vintage folder.

    python scripts/fetch_fredmd.py                       # current MD and QD
    python scripts/fetch_fredmd.py --months 2025-01 2025-02 --freq quarterly
    python scripts/fetch_fredmd.py --list                # what is on disk

The St. Louis Fed site stalls scripted downloads from some networks. If a
download fails, the error names the file to save from a browser instead
(https://www.stlouisfed.org/research/economists/mccracken/fred-databases).
"""
from __future__ import annotations

import argparse
import sys

from macrobot.data.fredmd import FREQUENCIES, FredMdSource, FredMdUnavailable


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--freq", choices=[*FREQUENCIES, "both"], default="both")
    p.add_argument("--months", nargs="*", default=["current"],
                   help="vintage months as YYYY-MM, or 'current'")
    p.add_argument("--list", action="store_true", help="list vintages on disk and exit")
    args = p.parse_args()
    freqs = FREQUENCIES if args.freq == "both" else (args.freq,)
    failed = 0
    for f in freqs:
        src = FredMdSource(f)
        if args.list:
            vs = [v.strftime("%Y-%m") for v in src.vintages()]
            cur = " + current.csv" if (src.directory / "current.csv").exists() else ""
            print(f"{f}: {len(vs)} vintages{cur} in {src.directory}"
                  + (f" ({vs[0]} … {vs[-1]})" if vs else ""))
            continue
        for m in args.months:
            try:
                print(f"{f} {m}: saved {src.download_vintage(m)}")
            except FredMdUnavailable as exc:
                failed += 1
                print(f"{f} {m}: FAILED: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
