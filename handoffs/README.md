# handoffs

Contracts for the files the sibling projects hand each other. No project imports another; each
writes files the others read. This package is the one place that says, for every hand-off:

| name | producer → consumer | default location (under the workspace) | stale after | schema |
|---|---|---|---|---|
| `macrobot_bundle` | macro-research → situation-monitor | `macro-research/data/forecasts/` (manifest, metrics CSV, views JSON) | 4 days | `tcred_schema_version` 0.x |
| `corpcredit_series` | corp-credit → situation-monitor | `corp-credit/data/dashboard_export/tcred_series.json` | 2 days | `tcred_series/1` |
| `macro_scenarios` | macro-research → corp-credit | `macro-research/data/forecasts/scenario_paths_for_corpcredit.json` | 400 days | `macro_scenario_paths/1` |

Producers check what they are about to write (`check_doc`) and raise `ContractError` before writing
anything. Consumers check what they find (`validate`) and refuse a file that breaks the contract
instead of half-ingesting it. The situation monitor's DATA health modal shows every hand-off's age,
schema and problems (`status_all`).

Standard library only (Python 3.11+), so any project can install it whatever its pinned dependencies:

```bash
<venv>/bin/pip install -e <path-to>/situation-monitor/handoffs
python -m handoffs            # status table; exit 1 if anything is missing or invalid
python -m handoffs --json
```

## Locations

`handoffs.path(name)` resolves, in order:

1. the hand-off's env var: `MACRO_FORECASTS_DIR`, `CORPCREDIT_EXPORT`, `MACROBOT_SCENARIOS`;
2. `[paths]` in `~/.config/tcred/handoffs.toml`;
3. `<workspace>/<default>`. The workspace is `$TCRED_WORKSPACE`, else `workspace =` in handoffs.toml,
   else the home directory.

Moving a project to another folder or machine is a config edit:

```toml
# ~/.config/tcred/handoffs.toml
workspace = "~/code"                 # where the repos sit side by side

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

Tests: `pytest handoffs/tests` (from the situation-monitor root, any venv with pytest).
