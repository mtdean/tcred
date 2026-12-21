"""Where each hand-off lives.

Resolution order for `path(name)`:
  1. the hand-off's own env var (MACRO_FORECASTS_DIR, CORPCREDIT_EXPORT, MACROBOT_SCENARIOS), if set;
  2. `[paths] <name> = "..."` in <config dir>/handoffs.toml;
  3. <workspace>/<default>, where the workspace is $TCRED_WORKSPACE, else `workspace = "..."` in
     handoffs.toml, else the home directory (the repos sit side by side there).

Config dir: $TCRED_CONFIG_DIR, else ~/.config/tcred. Moving a project to another machine or folder is
a handoffs.toml edit, not a code change.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from handoffs.registry import get


def config_dir() -> Path:
    return Path(os.environ.get("TCRED_CONFIG_DIR") or Path.home() / ".config" / "tcred").expanduser()


def _config() -> dict:
    f = config_dir() / "handoffs.toml"
    if not f.exists():
        return {}
    with f.open("rb") as fh:
        return tomllib.load(fh)


def workspace() -> Path:
    env = os.environ.get("TCRED_WORKSPACE")
    if env:
        return Path(env).expanduser()
    ws = _config().get("workspace")
    return Path(ws).expanduser() if ws else Path.home()


def path(name: str) -> Path:
    h = get(name)
    env = os.environ.get(h.env_var)
    if env:
        return Path(env).expanduser()
    configured = (_config().get("paths") or {}).get(name)
    if configured:
        return Path(configured).expanduser()
    return workspace() / h.default
