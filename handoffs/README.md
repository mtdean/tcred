# handoffs

Contracts for the files the sibling projects hand each other. No project imports another; each
writes files (or, for tcred-data, a SQLite store) the others read. This package is the one place that says, for every hand-off:

| name | producer → consumer | default location (under the workspace) | stale after | schema |
|---|---|---|---|---|
| `macrobot_bundle` | macrobot → tcred-data (+ the dashboard reads the views JSON) | `macrobot/data/forecasts/` (manifest, metrics CSV, views JSON) | 4 days | `tcred_schema_version` 0.x |
| `corpcredit_series` | corp-credit → tcred-data | `corp-credit/data/dashboard_export/tcred_series.json` | 2 days | `tcred_series/1` |
| `tcred_store` | tcred-data → situation-monitor | `tcred-data/data/monitor.db` (SQLite; env `MONITOR_DB_PATH`) | 2 days since the last successful job | `tcred_store/1` |
| `macro_scenarios` | macrobot → corp-credit | `macrobot/data/forecasts/scenario_paths_for_corpcredit.json` | 400 days | `macro_scenario_paths/1` |

The store is a database rather than a file: `handoffs.store` holds its schema, the connection
settings both processes use, who may write which table (`DATA_TABLES` tcred-data, `APP_TABLES` the
dashboard, `meta`/`job_runs` shared) and `validate_store`. Both sides call `store.init(path)`.

Producers check what they are about to write (`check_doc`) and raise `ContractError` before writing
anything. Consumers check what they find (`validate`) and refuse a file that breaks the contract
instead of half-ingesting it. The situation monitor's DATA health modal shows every hand-off's age,
schema and problems (`status_all`).

Standard library only (Python 3.11+), so any project can install it whatever its pinned dependencies:

```bash
<venv>/bin/pip install -e <monorepo>/handoffs
python -m handoffs            # status table; exit 1 if anything is missing or invalid
python -m handoffs --json
```

## Locations

`handoffs.path(name)` resolves, in order:

1. the hand-off's env var: `MACRO_FORECASTS_DIR`, `CORPCREDIT_EXPORT`, `MACROBOT_SCENARIOS`;
2. `[paths]` in `~/.config/tcred/handoffs.toml`;
3. `<workspace>/<default>`. The workspace is `$TCRED_WORKSPACE`, else `workspace =` in handoffs.toml,
   else the monorepo root (this package lives at `<root>/handoffs`, installed editable).

Inside the monorepo nothing needs configuring. To point one hand-off somewhere else:

```toml
# ~/.config/tcred/handoffs.toml

[paths]
macro_scenarios = "~/Downloads/scenario_paths_for_corpcredit.json"   # one-off override
```

The config directory itself is `$TCRED_CONFIG_DIR`, else `~/.config/tcred`.

## Shared keys

Keys more than one project needs (FRED, SEC/EDGAR user agent, ...) live once in
`~/.config/tcred/shared.env` (`$TCRED_SHARED_ENV` overrides), outside every repo. Each project imports
only the keys it knows, and its own `.env` wins. The situation monitor loads it via
`handoffs.load_shared_env()`; corp-credit and oil-and-gas use their own few-line loaders
(`paths.shared_env_path()`) pointing at the same file.

## Changing a contract

Adding keys or columns is free: the validators ignore what they don't check. Removing or retyping
something a validator checks is a breaking change. Bump the schema, update `src/handoffs/contracts.py` and every
consumer in the same change, and let the producer tests (each producer repo has one that runs its
export through `handoffs.validate`) tell you if anything else still needs updating.

Tests: `pytest handoffs/tests` (from the monorepo root, any venv with pytest).
