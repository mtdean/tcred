#!/usr/bin/env python
"""Reproduction check: macrobot Excess Bond Premium recession-risk probit.

Run on a machine with network access and `FRED_API_KEY` set. It (1) loads the Fed-published
GZ spread / EBP series and FRED controls (term slope, real funds rate, NBER recessions),
(2) fits the GZ recession-risk probit (recession within the configured horizon on EBP +
slope + real funds rate), and (3) reports the probit coefficients, in-sample AUC, and the
current recession probability — then writes the fitted path to CSV (+ plot if matplotlib).

This reproduces the *decision-relevant* GZ result on public data. The original bond-level
EBP construction needs a corporate-bond micro panel (not fully public); see
knowledge/papers/gilchrist-zakrajsek-2012.md.

Examples:
    python scripts/validate_ebp.py
    python scripts/validate_ebp.py --start 1973-01-01 --horizon 12
    python scripts/validate_ebp.py --fed-ebp-file ebp_csv.csv
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", type=lambda s: date.fromisoformat(s), default=None,
                   help="earliest observation date (YYYY-MM-DD) for the FRED pull")
    p.add_argument("--horizon", type=int, default=12, help="recession horizon in months")
    p.add_argument("--fed-ebp-file", default=None,
                   help="local path to the Fed EBP CSV (skips the download)")
    p.add_argument("--out-dir", default="data/forecasts")
    args = p.parse_args(argv)

    from macrobot.models.credit.ebp import EBPConfig, ExcessBondPremiumModel

    cfg = EBPConfig(recession_horizon_m=args.horizon)
    if args.fed_ebp_file:
        cfg = EBPConfig(recession_horizon_m=args.horizon, fed_ebp_url=args.fed_ebp_file)

    print("Fitting EBP recession-risk probit from Fed EBP + FRED controls ...")
    fetch_kw = {"start": args.start} if args.start else {}
    model = ExcessBondPremiumModel.from_fred(cfg, **fetch_kw)

    rep = model.reproduce()
    print("\n=== EBP recession-risk probit ===")
    print("  coefficients:")
    for name, val in model.coefficients().items():
        print(f"    {name:>10}: {val:+.4f}")
    print(f"  in-sample AUC ({args.horizon}m): {rep.achieved:.3f}  "
          f"(target {model.config.auc_target} ± {model.config.auc_tolerance})")
    print(f"  verdict: {'PASS' if rep.passed else 'BELOW THRESHOLD'}")

    fc = model.forecast().frame.set_index("variable")["point"]
    print(f"\n  current EBP: {fc['ebp']:+.2f} pp | GZ spread: {fc['gz_spread']:.2f} pp")
    prob = fc[f"recession_prob_{args.horizon}m"]
    print(f"  current P(recession within {args.horizon}m): {prob:.1%}")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prob = model.recession_probability()
    panel = model._require_fit().panel
    out = pd.concat([panel["ebp"], panel.get("gz_spread"), prob], axis=1)
    csv_path = out_dir / "ebp_recession_prob.csv"
    out.to_csv(csv_path)
    print(f"\nWrote {csv_path} ({len(out)} rows)")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax1 = plt.subplots(figsize=(11, 5))
        ax1.plot(panel.index, panel["ebp"], color="tab:blue", label="EBP (pp)")
        ax1.set_ylabel("EBP (percentage points)", color="tab:blue")
        ax2 = ax1.twinx()
        ax2.plot(prob.index, prob.to_numpy(), color="tab:red", label="P(recession)")
        ax2.set_ylabel(f"P(recession within {args.horizon}m)", color="tab:red")
        ax1.set_title("Excess Bond Premium & fitted recession probability")
        fig_path = out_dir / "ebp_recession_prob.png"
        fig.savefig(fig_path, dpi=120, bbox_inches="tight")
        print(f"Wrote {fig_path}")
    except Exception as e:
        print(f"(skipped plot: {e})")

    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
