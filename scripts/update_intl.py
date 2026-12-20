#!/usr/bin/env python
"""Refresh the international credit data and its coverage report.

Downloads (or reuses, within each source's cache TTL: 7 days) BIS, IMF FSI, OECD, ECB and
Eurostat, writes the combined panel to data/cache/intl/panel.parquet and the coverage table to
docs/international_coverage.md. A failed source is reported and skipped. See docs/INTERNATIONAL.md.

    python scripts/update_intl.py            # refresh stale sources, rebuild panel + report
    python scripts/update_intl.py --force    # ignore the cache TTL (re-download everything)
    python scripts/update_intl.py --modeling # also crisis dates, JST and the modeling tables
                                             # (data/intl/modeling.py) + their data card
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--force", action="store_true", help="re-download every source")
    p.add_argument("--modeling", action="store_true",
                   help="also build the modeling tables and docs/international_modeling_data.md")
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
    if args.modeling:
        from macrobot.data.intl import modeling as M
        from macrobot.data.intl.crises import ESRBCrisesSource, JSTSource, crisis_events

        jst, esrb = JSTSource(), ESRBCrisesSource()
        if args.force:
            jst.cache_ttl_hours = esrb.cache_ttl_hours = 0.0
        events = crisis_events(jst, esrb)
        q = M.quarterly_panel(df, events)
        a = M.jst_annual_panel(jst.raw())
        paths = M.modeling_paths()
        q.to_parquet(paths["quarterly"], index=False)
        a.to_parquet(paths["jst"], index=False)
        print(f"modeling: {len(q):,} country-quarters, {len(a):,} JST country-years -> "
              f"{paths['quarterly'].parent}")
        print(f"data card: {M.write_data_card(q, a, events)}")
    for k, v in errors.items():
        print(f"FAILED {k}: {v}", file=sys.stderr)
    return 1 if len(errors) >= len(sources) else 0


if __name__ == "__main__":
    raise SystemExit(main())
