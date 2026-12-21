"""The hand-offs: who writes each file, who reads it, where it lives by default, how stale it may get."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Handoff:
    name: str
    label: str
    producer: str                  # repo directory name under the workspace
    consumers: tuple[str, ...]
    kind: str                      # "file" | "dir" | "sqlite"
    env_var: str                   # overrides the location (kept from before this package existed)
    default: str                   # relative to the workspace
    max_age_days: int | None       # older than this (by the file's own generated date) is stale
    schema: str                    # current schema, for display
    cadence: str                   # how often the producer writes it


HANDOFFS: tuple[Handoff, ...] = (
    Handoff(
        name="macrobot_bundle",
        label="macrobot forecast bundle",
        producer="macrobot",
        consumers=("tcred-data", "situation-monitor"),   # tcred-data ingests; the dashboard reads the views JSON
        kind="dir",
        env_var="MACRO_FORECASTS_DIR",
        default="macrobot/data/forecasts",
        max_age_days=4,                       # weekdays 07:00, so Friday's bundle is 3 days old on Monday
        schema="tcred_schema_version 0.x",
        cadence="weekdays 07:00 (scripts/daily_refresh.sh)",
    ),
    Handoff(
        name="corpcredit_series",
        label="corp-credit series export",
        producer="corp-credit",
        consumers=("tcred-data",),
        kind="file",
        env_var="CORPCREDIT_EXPORT",
        default="corp-credit/data/dashboard_export/tcred_series.json",
        max_age_days=2,                       # daily 02:30
        schema="tcred_series/1",
        cadence="daily 02:30 (scripts/update.sh → corpcredit export-tcred)",
    ),
    Handoff(
        name="macro_scenarios",
        label="macrobot scenario paths",
        producer="macrobot",
        consumers=("corp-credit",),
        kind="file",
        env_var="MACROBOT_SCENARIOS",
        default="macrobot/data/forecasts/scenario_paths_for_corpcredit.json",
        max_age_days=400,                     # the Fed publishes supervisory scenarios once a year
        schema="macro_scenario_paths/1",
        cadence="manual (scripts/export_scenarios_for_corpcredit.py), yearly with the Fed scenarios",
    ),
    Handoff(
        name="tcred_store",
        label="tcred data store (SQLite)",
        producer="tcred-data",
        consumers=("situation-monitor",),
        kind="sqlite",
        env_var="MONITOR_DB_PATH",
        default="tcred-data/data/monitor.db",
        max_age_days=2,
        schema="tcred_store/1 (handoffs.store)",
        cadence="continuous: tcred-data's scheduler (feeds hourly, FRED/markets daily, ...)",
    ),
)

_BY_NAME = {h.name: h for h in HANDOFFS}


def get(name: str) -> Handoff:
    try:
        return _BY_NAME[name]
    except KeyError:
        raise KeyError(f"unknown hand-off {name!r}; known: {', '.join(_BY_NAME)}") from None
