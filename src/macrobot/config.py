"""Global settings and paths. No secrets in source — keys come from the environment."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Repo root = two levels up from this file (src/macrobot/config.py -> repo root).
REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    """Process-wide configuration, resolved from env with sane defaults."""

    repo_root: Path = REPO_ROOT
    cache_dir: Path = field(default=REPO_ROOT / "data" / "cache")
    forecast_dir: Path = field(default=REPO_ROOT / "data" / "forecasts")
    # Desk marks and the user's own deal structures (git-ignored; see
    # synthesis/desk_inputs.py). Empty or missing = generic placeholders only.
    desk_private_dir: Path = field(default=REPO_ROOT / "data" / "desk" / "private")
    fred_api_key: str | None = field(default_factory=lambda: os.getenv("FRED_API_KEY"))
    bea_api_key: str | None = field(default_factory=lambda: os.getenv("BEA_API_KEY"))
    bls_api_key: str | None = field(default_factory=lambda: os.getenv("BLS_API_KEY"))
    seed: int = 20260529

    def require_fred(self) -> str:
        if not self.fred_api_key:
            raise RuntimeError("FRED_API_KEY is not set in the environment.")
        return self.fred_api_key


SETTINGS = Settings()
