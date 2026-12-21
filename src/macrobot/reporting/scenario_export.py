"""Macro scenario paths for corp-credit's loss engine (file hand-off; no imports either way).

`export()` writes `data/forecasts/scenario_paths_for_corpcredit.json`, schema
`macro_scenario_paths/1`:

    {"schema": "macro_scenario_paths/1", "generated": "YYYY-MM-DD", "source": "macrobot",
     "scenarios": [{"name": "fed_ccar_2026_severely_adverse",
                    "description": "...",
                    "quarters": ["2026-03-31", ...],             # quarter ends
                    "variables": {"unemployment_rate": [...],     # %, level
                                  "bbb_spread": [...],            # pp, BBB yield − 10y Treasury
                                  "real_gdp_growth": [...],       # % annualised q/q
                                  "treasury_10y": [...]},         # %
                    "units": {...}}]}

Scenarios: the Fed's supervisory baseline and severely adverse paths (scenarios/fed_ccar.py, read
from the cached Fed CSV, downloaded if missing). corp-credit reads the file with
`corpcredit macro-scenarios` and maps each path onto its systematic credit factor Z (regression
on its own history: Z on the 4-quarter change in unemployment and the Baa−10y spread), writing
scenario files its `simulate --scenario` accepts. After corp-credit moves to the work computer,
copy this file across (or set CORPCREDIT's MACROBOT_SCENARIOS path). Agreed with the user
2026-12-20 ("needs-you" item 4).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS

SCHEMA = "macro_scenario_paths/1"
FED_SCENARIOS = ("baseline", "severely_adverse")
UNITS = {"unemployment_rate": "% of labour force", "bbb_spread": "pp (BBB yield − 10y Treasury)",
         "real_gdp_growth": "% annualised q/q", "treasury_10y": "%"}


def fed_paths(year: int = 2026, cache_dir: Path | None = None) -> list[dict]:
    from macrobot.scenarios.fed_ccar import _cache_path, _parse_quarter, load_fed_ccar

    cache_dir = cache_dir or SETTINGS.cache_dir
    out = []
    for sc in FED_SCENARIOS:
        path = _cache_path(year, sc, cache_dir)
        if not path.exists():
            load_fed_ccar(sc, year=year, cache_dir=cache_dir)   # downloads and caches
        raw = pd.read_csv(path)
        q = [str(_parse_quarter(s).date()) for s in raw["Date"]]
        out.append({
            "name": f"fed_ccar_{year}_{sc}",
            "description": f"Federal Reserve {year} supervisory {sc.replace('_', ' ')} scenario "
                           "(domestic variables)",
            "quarters": q,
            "variables": {
                "unemployment_rate": raw["Unemployment rate"].astype(float).round(3).tolist(),
                "bbb_spread": (raw["BBB corporate yield"] - raw["10-year Treasury yield"])
                .astype(float).round(3).tolist(),
                "real_gdp_growth": raw["Real GDP growth"].astype(float).round(3).tolist(),
                "treasury_10y": raw["10-year Treasury yield"].astype(float).round(3).tolist()},
            "units": UNITS})
    return out


def export(path: Path | None = None, year: int = 2026) -> Path:
    doc = {"schema": SCHEMA, "generated": str(date.today()), "source": "macrobot",
           "scenarios": fed_paths(year)}
    try:   # contract shared with corp-credit (situation-monitor/handoffs)
        import handoffs
        handoffs.check_doc("macro_scenarios", None, doc)
    except ImportError:
        pass
    out = path or SETTINGS.forecast_dir / "scenario_paths_for_corpcredit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1))
    return out
