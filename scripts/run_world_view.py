#!/usr/bin/env python
"""Build the world credit view from the international models' artifacts (synthesis only).

Reads data/forecasts/{global_credit_cycle_latest, panel_lp_country_forecasts,
global_local_attribution, global_local_world, global_local_sync, crisis_logit_scores}.csv and
writes data/forecasts/world_credit_view.{csv,json} and docs/world_credit_view.md. Run after the
models (the daily refresh runs it after update_forecasts).

    python scripts/run_world_view.py
"""
from __future__ import annotations


def main() -> int:
    from macrobot.config import SETTINGS
    from macrobot.synthesis import world_credit_view as W

    t, summary = W.build(SETTINGS.forecast_dir)
    doc = SETTINGS.repo_root / "docs" / "world_credit_view.md"
    W.write(t, summary, SETTINGS.forecast_dir, doc)
    print(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
