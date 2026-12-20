#!/usr/bin/env python
"""Refresh the international credit data and its coverage report.

Downloads (or reuses, within each source's cache TTL: 7 days) BIS, IMF FSI, OECD, ECB and
Eurostat, writes the combined panel to data/cache/intl/panel.parquet and the coverage table to
docs/international_coverage.md. A failed source is reported and skipped. See docs/INTERNATIONAL.md.

    python scripts/update_intl.py            # refresh stale sources, rebuild panel + report
    python scripts/update_intl.py --force    # ignore the cache TTL (re-download everything)
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--force", action="store_true", help="re-download every source")
    args = p.parse_args(argv)

    from macrobot.data.intl import panel as P

    sources = P.default_sources()
    if args.force:
        for s in sources:
            s.cache_ttl_hours = 0.0
    df, errors = P.build_panel(sources)
    cov = P.coverage(df)
    path = P.write_coverage_md(cov, df, errors)
    print(f"panel: {len(df):,} obs, {df['series_id'].nunique():,} series -> {P.panel_path()}")
    print(f"coverage: {path}")
    for k, v in errors.items():
        print(f"FAILED {k}: {v}", file=sys.stderr)
    return 1 if len(errors) >= len(sources) else 0


if __name__ == "__main__":
    raise SystemExit(main())
