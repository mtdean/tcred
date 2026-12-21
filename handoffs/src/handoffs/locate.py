"""Where each hand-off lives.

Resolution order for `path(name)`:
  1. the hand-off's own env var (MACRO_FORECASTS_DIR, CORPCREDIT_EXPORT, MACROBOT_SCENARIOS), if set;
  2. `[paths] <name> = "..."` in <config dir>/handoffs.toml;
  3. <workspace>/<default>, where the workspace is $TCRED_WORKSPACE, else `workspace = "..."` in
     handoffs.toml, else the monorepo root this package sits in (the projects are its folders).

Config dir: $TCRED_CONFIG_DIR, else ~/.config/tcred. Moving a project to another machine or folder is
a handoffs.toml edit, not a code change.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from handoffs.registry import get

# <root>/handoffs/src/handoffs/locate.py -> <root>, when installed editable from the monorepo.
_MONOREPO = Path(__file__).resolve().parents[3]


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
    if ws:
        return Path(ws).expanduser()
    if (_MONOREPO / "handoffs" / "pyproject.toml").exists():
        return _MONOREPO
    return Path.home()   # a non-editable install outside the monorepo


def path(name: str) -> Path:
    h = get(name)
    env = os.environ.get(h.env_var)
    if env:
        return Path(env).expanduser()
    configured = (_config().get("paths") or {}).get(name)
    if configured:
        return Path(configured).expanduser()
    return workspace() / h.default
