"""Shared keys (FRED, EIA, SEC user agent, ...) in one file outside every repo.

Default: <config dir>/shared.env (~/.config/tcred/shared.env); override with $TCRED_SHARED_ENV.
Plain KEY=VALUE lines. Values never override variables already set, and callers pass the keys they
understand so unrelated secrets never land in their process.

corp-credit and oil-and-gas read the same file with their own few-line loaders (they don't depend on
this package just for that); keep the location in step with `shared_env_path` below.
"""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from handoffs.locate import config_dir


def shared_env_path() -> Path:
    return Path(os.environ.get("TCRED_SHARED_ENV") or config_dir() / "shared.env").expanduser()


def parse_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_shared_env(keys: Iterable[str] | None = None, path: Path | None = None) -> list[str]:
    """Set missing env vars from the shared file; returns the names it set."""
    wanted = set(keys) if keys is not None else None
    set_now = []
    for k, v in parse_env(path or shared_env_path()).items():
        if v and (wanted is None or k in wanted) and not os.environ.get(k):
            os.environ[k] = v
            set_now.append(k)
    return set_now
