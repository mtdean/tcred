#!/usr/bin/env python
"""Read the ForecastStore and form cross-model views: scenario panels, pairwise
coherence checks, qualitative regime labels.

Run after `update_forecasts.py` (which populates the untagged baseline) and one
or more `run_scenario.py` calls (which append tagged scenario paths — including
the Fed Baseline as `fed_ccar_<year>_baseline`). Writes one consolidated CSV per
panel built and prints the regime call + coherence checks to stdout. Read-only.

Examples:
    # Default: regime view + coherence on the untagged baseline run
    python scripts/run_synthesis.py

    # Regime view + coherence on a specific scenario
    python scripts/run_synthesis.py --view fed_ccar_2026_severely_adverse

    # Side-by-side panel of two scenarios (writes CSV + prints preview)
    python scripts/run_synthesis.py \\
        --panel fed_ccar_2026_baseline fed_ccar_2026_severely_adverse
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--view", default=None,
                   help="Scenario to form a regime view & coherence checks for "
                        "(use the tagged scenario name; default = untagged baseline).")
    p.add_argument("--panel", nargs=2, metavar=("A", "B"), default=None,
                   help="Two scenario names to build a side-by-side panel for "
                        "(rows: step × variable, columns: A, B, delta).")
    p.add_argument("--out-dir", default="data/forecasts")
    args = p.parse_args(argv)

    from macrobot.forecasts.store import ForecastStore
    from macrobot.synthesis import (
        cross_model_coherence,
        regime_view,
        scenario_panel,
    )

    store = ForecastStore()
    df_all = store.load()
    if df_all.empty:
        print("ForecastStore is empty — run scripts/update_forecasts.py first.")
        return 1

    tagged = sorted(df_all["scenario"].dropna().unique().tolist())
    has_untagged = df_all["scenario"].isna().any()
    print(f"Store: {len(df_all)} rows | "
          f"untagged baseline: {'yes' if has_untagged else 'no'} | "
          f"tagged scenarios: {tagged or '(none)'}")

    # --- regime view + coherence on `--view` (or untagged baseline if absent)
    label = args.view or "baseline (untagged)"
    rv = regime_view(store, scenario=args.view)
    print(f"\n=== Regime view ({label}) ===")
    print(f"  credit_regime  : {rv.credit_regime}")
    print(f"  rate_regime    : {rv.rate_regime}")
    print(f"  recession_risk : {rv.recession_risk}")
    print(f"  curve_inverted : {rv.curve_inverted}")
    print("  evidence:")
    for k, v in rv.evidence.items():
        s = f"{v:8.3f}" if v == v else "     NaN"   # NaN check
        print(f"    {k:<18} = {s}")

    coh = cross_model_coherence(store, scenario=args.view)
    print(f"\n=== Coherence checks ({label}) ===")
    if coh.empty:
        print("  (no model outputs found for this scenario)")
    else:
        cols = ["name", "model_a", "model_b", "value_a", "value_b", "gap", "label"]
        print(coh[cols].to_string(index=False))

    # --- side-by-side panel
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if args.panel is not None:
        a, b = args.panel
        panel = scenario_panel(store, scenarios=[a, b])
        if panel.empty:
            print(f"\n=== Panel: {a} vs {b} ===  (no overlapping rows)")
        else:
            csv_path = out / f"synthesis_panel_{a}_vs_{b}.csv"
            panel.to_csv(csv_path)
            print(f"\n=== Panel: {a} vs {b} (preview) ===")
            print(panel.round(3).head(20).to_string())
            print(f"\nWrote {csv_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
