"""Per-scenario reporting: tidy summary table + 4-panel diagnostic chart.

`scenario_summary(result, sw, acm, ebp)` is the headline tidy frame a credit/rates
desk reads — one row per scenario step with the variables that matter for the view
(real GDP growth, inflation, FFR, 3m/10y yields, the term-premium component, the
mapped EBP, and the 12-month recession probability). `scenario_to_csv_and_png`
writes that table to disk and (when matplotlib is available) a 2×2 chart of
the macro path, rates curve, term-premium decomposition, and credit/recession
panel — mirroring the existing `validate_*.py` artifact convention.

Both helpers consume the `ScenarioResult` produced by
`macrobot.scenarios.ccar.run_ccar_scenario` and the three fitted model handles
(so the EBP probit horizon, ACM report maturities, etc. can be discovered).
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from macrobot.models.credit.ebp import ExcessBondPremiumModel
    from macrobot.models.dsge.smets_wouters import SmetsWoutersModel
    from macrobot.models.term_structure.acm import ACMModel
    from macrobot.scenarios.base import ScenarioResult


def _pivot(fc: object) -> pd.DataFrame:
    return fc.frame.pivot(index="horizon", columns="variable", values="point")  # type: ignore[attr-defined]


def scenario_summary(
    result: ScenarioResult,
    sw: SmetsWoutersModel,
    acm: ACMModel,
    ebp: ExcessBondPremiumModel,
) -> pd.DataFrame:
    """Return a per-quarter tidy summary frame combining SW + ACM + EBP outputs.

    Columns:
        gdp_growth_q, inflation_q, ffr_q     — SW observables (quarterly %)
        y_3m, y_120m, tp_120m, erate_120m    — ACM annualized % at the headline maturities
        slope                                — 10y − 3m (annualized %)
        ebp, recession_prob_{h}m             — EBP probit input and output
        shock_{name}                         — implied SW shocks scaled to 1-σ units

    The resulting frame is what `scenario_to_csv_and_png` persists, and is also
    convenient for ad-hoc analysis (`scenario_summary(...).plot(subplots=True)`).
    """
    sw_w = _pivot(result.forecasts[sw.model_id])
    acm_w = _pivot(result.forecasts[acm.model_id])
    ebp_w = _pivot(result.forecasts[ebp.model_id])

    ebp_h = ebp._require_fit().horizon

    def _opt(df: pd.DataFrame, col: str) -> pd.Series:
        return df[col] if col in df.columns else pd.Series(dtype=float)

    cols: dict[str, pd.Series] = {
        "gdp_growth_q": sw_w["dy"],
        "inflation_q":  sw_w["pinfobs"],
        "ffr_q":        sw_w["robs"],
        "y_3m":         _opt(acm_w, "y_3m"),
        "y_120m":       _opt(acm_w, "y_120m"),
        "erate_120m":   _opt(acm_w, "erate_120m"),
        "tp_120m":      _opt(acm_w, "tp_120m"),
        "ebp":          ebp_w["ebp"],
        f"recession_prob_{ebp_h}m": ebp_w[f"recession_prob_{ebp_h}m"],
    }
    if "y_3m" in acm_w.columns and "y_120m" in acm_w.columns:
        cols["slope"] = acm_w["y_120m"] - acm_w["y_3m"]

    summary = pd.DataFrame(cols)

    # Implied SW shocks scaled to 1-σ units (clip to model's canonical shock list)
    sw_shocks = result.implied_shocks.get(sw.model_id)
    if sw_shocks is not None:
        from macrobot.models.dsge.smets_wouters import SHOCKS

        for s in SHOCKS:
            if s in sw_shocks.frame.columns:
                sig = getattr(sw.config, f"sig_{s}", 1.0)
                summary[f"shock_{s}_sd"] = sw_shocks.frame[s].to_numpy() / sig

    summary.index.name = "step"
    return summary


def scenario_to_csv_and_png(
    result: ScenarioResult,
    sw: SmetsWoutersModel,
    acm: ACMModel,
    ebp: ExcessBondPremiumModel,
    *,
    out_dir: str | Path = "data/forecasts",
    name: str | None = None,
) -> dict[str, Path]:
    """Persist a scenario's summary as a CSV (+ a 2×2 PNG chart if matplotlib is present).

    The output file stems use `name` (default: `result.scenario`); the function
    returns the written paths so callers can log them. Matplotlib is treated as
    optional — if not installed, only the CSV is written and the PNG is skipped.
    """
    name = name or result.scenario
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = scenario_summary(result, sw, acm, ebp)
    csv_path = out / f"scenario_{name}.csv"
    summary.to_csv(csv_path)
    written = {"csv": csv_path}

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:                                       # pragma: no cover
        return written

    fig, ax = plt.subplots(2, 2, figsize=(11, 7), constrained_layout=True)
    x = summary.index.to_numpy()

    # 1) Macro path: GDP growth & inflation (q%)
    ax[0, 0].plot(x, summary["gdp_growth_q"], "o-", label="Real GDP growth (q%)")
    ax[0, 0].plot(x, summary["inflation_q"], "s-", label="Inflation (q%)")
    ax[0, 0].axhline(0, color="grey", lw=0.5)
    ax[0, 0].set_title("Macro path")
    ax[0, 0].set_xlabel("scenario quarter")
    ax[0, 0].legend(fontsize=9)

    # 2) Rates: 3m and 10y (annualized %)
    ax[0, 1].plot(x, summary["y_3m"], "o-", label="3m Treasury (a%)")
    ax[0, 1].plot(x, summary["y_120m"], "s-", label="10y Treasury (a%)")
    ax[0, 1].set_title("Treasury rates")
    ax[0, 1].set_xlabel("scenario quarter")
    ax[0, 1].legend(fontsize=9)

    # 3) Term-premium decomposition (10y)
    ax[1, 0].plot(x, summary["y_120m"], "o-", color="black", label="10y yield")
    ax[1, 0].plot(x, summary["erate_120m"], "s--", color="tab:blue", label="E[avg short rate]")
    ax[1, 0].plot(x, summary["tp_120m"], "^--", color="tab:red", label="Term premium")
    ax[1, 0].axhline(0, color="grey", lw=0.5)
    ax[1, 0].set_title("10y yield decomposition")
    ax[1, 0].set_xlabel("scenario quarter")
    ax[1, 0].legend(fontsize=9)

    # 4) Credit + recession risk (twin axis)
    ax_l = ax[1, 1]
    ax_r = ax_l.twinx()
    ebp_h = ebp._require_fit().horizon
    prob_col = f"recession_prob_{ebp_h}m"
    line1, = ax_l.plot(x, summary["ebp"], "o-", color="tab:blue", label="EBP (pp)")
    line2, = ax_r.plot(x, summary[prob_col], "s-", color="tab:red",
                      label=f"P(recession {ebp_h}m)")
    ax_l.set_ylabel("EBP (pp)", color="tab:blue")
    ax_r.set_ylabel(f"P(recession {ebp_h}m)", color="tab:red")
    ax_l.set_xlabel("scenario quarter")
    ax_l.set_title("Credit & recession risk")
    ax_l.legend(handles=[line1, line2], fontsize=9, loc="upper right")

    fig.suptitle(f"Scenario: {name}", fontsize=12, weight="bold")
    png_path = out / f"scenario_{name}.png"
    fig.savefig(png_path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    written["png"] = png_path
    return written


__all__ = ["scenario_summary", "scenario_to_csv_and_png"]
