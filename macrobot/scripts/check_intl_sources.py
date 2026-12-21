#!/usr/bin/env python
"""Health check for the international credit-cycle data and models.

Reference: docs/INTERNATIONAL_SOURCES.md (each source) and docs/INTERNATIONAL_ARCHITECTURE.md
(how the pieces fit). For every source: cache files and their age, rows / series / countries, the
latest period and any error; then the derived artifacts (panel, modeling tables, model outputs)
and their age. Reads the caches only — no downloads — unless --refresh is given (then stale caches
re-download, as the daily refresh does).

    python scripts/check_intl_sources.py            # offline status
    python scripts/check_intl_sources.py --refresh  # re-download stale sources first

Exit 1 if any source fails to load or the panel / quarterly modeling table is missing.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path


def age(path: Path) -> str:
    h = (time.time() - path.stat().st_mtime) / 3600
    return f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} d"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--refresh", action="store_true", help="allow stale caches to re-download")
    args = p.parse_args(argv)

    from macrobot.config import SETTINGS
    from macrobot.data.intl.crises import LV_PATH, ESRBCrisesSource, JSTSource, laeven_valencia
    from macrobot.data.intl.modeling import modeling_paths
    from macrobot.data.intl.panel import default_sources, panel_path

    bad = 0
    print(f"{'source':<16} {'status':<7} {'rows':>8} {'series':>7} {'ctry':>5} "
          f"{'latest':<11} cache", flush=True)
    for src in [*default_sources(), JSTSource()]:
        if not args.refresh:
            src.cache_ttl_hours = 1e9
        files = sorted(src.cache_dir.glob("*")) if src.cache_dir.exists() else []
        oldest = min(files, key=lambda f: f.stat().st_mtime) if files else None
        try:
            t = src.tidy()
            errs = getattr(src, "errors", {})
            status = "WARN" if errs else "OK"
            print(f"{src.name:<16} {status:<7} {len(t):>8,} {t['series_id'].nunique():>7} "
                  f"{t['country'].nunique():>5} {str(t['period'].max().date()):<11} "
                  f"{len(files)} files, oldest {age(oldest) if oldest else '-'}", flush=True)
            for k, v in errs.items():
                print(f"{'':<16} part failed: {k}: {v[:120]}")
        except Exception as exc:  # noqa: BLE001 — report and continue
            bad += 1
            print(f"{src.name:<16} FAIL    {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    try:
        e = ESRBCrisesSource()
        if not args.refresh:
            e.cache_ttl_hours = 1e9
        ev = e.events()
        print(f"{'esrb_crises':<16} OK      {len(ev):>8} events, latest start "
              f"{ev['start'].max().date()}")
    except Exception as exc:  # noqa: BLE001
        bad += 1
        print(f"{'esrb_crises':<16} FAIL    {type(exc).__name__}: {str(exc)[:120]}")
    lv = laeven_valencia()
    print(f"{'laeven_valencia':<16} {'OK' if len(lv) else 'MISSING':<7} {len(lv):>8} events "
          f"({LV_PATH}; hand-saved, git-ignored)")
    print()
    fd = SETTINGS.forecast_dir
    artifacts = {"panel": panel_path(),
                 **{f"modeling_{k}": v for k, v in modeling_paths().items()},
                 "lp pressure": fd / "panel_lp_pressure.csv",
                 "lp irf": fd / "panel_lp_irf.csv",
                 "cycle latest": fd / "global_credit_cycle_latest.csv",
                 "global/local world": fd / "global_local_world.csv",
                 "crisis scores": fd / "crisis_logit_scores.csv"}
    for name, path in artifacts.items():
        ok = path.exists()
        if not ok and name in ("panel", "modeling_quarterly"):
            bad += 1
        print(f"{name:<20} {'OK' if ok else 'MISSING':<8} {age(path) if ok else '':>6}  {path}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
