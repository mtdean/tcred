"""World credit view: joins the model artifacts and applies the watch rules (offline)."""
from __future__ import annotations

import pandas as pd

from macrobot.synthesis import world_credit_view as W


def _artifacts(d):
    pd.DataFrame([
        {"country": "NO", "cycle": "corporate", "quarter": "2026-09-30", "B": 1.0, "S": 0.0,
         "dS": 0.0, "phase": "late-cycle", "thin": False, "drivers_build": "dsr (BIS) +1.6",
         "drivers_stress": ""},
        {"country": "NO", "cycle": "household", "quarter": "2026-09-30", "B": 1.1, "S": 0.1,
         "dS": 0.0, "phase": "late-cycle", "thin": False, "drivers_build": "dsr (BIS) +2.3",
         "drivers_stress": ""},
        {"country": "SE", "cycle": "household", "quarter": "2026-09-30", "B": -0.3, "S": -0.9,
         "dS": -0.8, "phase": "recovery", "thin": False, "drivers_build": "", "drivers_stress": ""},
        {"country": "XX", "cycle": "household", "quarter": "2026-09-30", "B": 0, "S": 0, "dS": 0,
         "phase": "recovery", "thin": True, "drivers_build": "", "drivers_stress": ""},
    ]).to_csv(d / "global_credit_cycle_latest.csv", index=False)
    pd.DataFrame([{"country": "NO", "target": "unemp", "spec": "core", "as_of": "2026-09-30",
                   "h": 12, "base_level": 4.0, "change": 1.1}]).to_csv(
        d / "panel_lp_country_forecasts.csv", index=False)
    pd.DataFrame([{"country": "SE", "block": "household_stress", "quarter": "2026-09-30",
                   "world_part": 0.1, "local_part": 0.7, "fitted": 0.8, "observed": 0.8,
                   "has_country_factor": True, "series": 3}]).to_csv(
        d / "global_local_attribution.csv", index=False)
    pd.DataFrame([{"country": "NO", "quarter": "2026-09-30", "p_crisis": 0.17,
                   "relative_to_base": 2.9, "spec": "scoring"},
                  {"country": "NO", "quarter": "2026-09-30", "p_crisis": 0.002,
                   "relative_to_base": 0.04, "spec": "global"}]).to_csv(
        d / "crisis_logit_scores.csv", index=False)


def test_view_flags_and_outputs(tmp_path):
    _artifacts(tmp_path)
    t, summary = W.build(tmp_path)
    t = t.set_index("country")
    assert "XX" not in t.index                                 # thin rows dropped
    assert t.loc["NO", "watch"] == "elevated" and t.loc["NO", "flags"] == "phase, losses, crisis"
    assert t.loc["SE", "watch"] == "watch" and t.loc["SE", "flags"] == "local"
    assert t.loc["NO", "crisis_p_global"] == 0.002 and "2.9× base" in t.loc["NO", "note"]
    assert summary["watch_counts"] == {"elevated": 1, "watch": 1}
    W.write(t.reset_index(), summary, tmp_path, tmp_path / "view.md")
    assert (tmp_path / "world_credit_view.json").exists()
    assert "| NO Norway | elevated |" in (tmp_path / "view.md").read_text()
