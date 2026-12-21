"""tcreddata/config.py — settings, YAML config and the store location for the data service."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

import handoffs

# <tcred-data>/src/tcreddata/config.py -> <tcred-data>
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = PROJECT_ROOT / "logs"

# This project's .env first (optional), then the keys shared across the monorepo
# (~/.config/tcred/shared.env: FRED, SEC user agent, Anthropic, Gmail). Neither overrides
# variables already set in the environment.
load_dotenv(PROJECT_ROOT / ".env")
handoffs.load_shared_env()


@lru_cache(maxsize=None)
def load_feeds() -> dict:
    with open(CONFIG_DIR / "feeds.yaml") as f:
        return yaml.safe_load(f)


@lru_cache(maxsize=None)
def load_data_sources() -> dict:
    with open(CONFIG_DIR / "data_sources.yaml") as f:
        return yaml.safe_load(f)


class Settings:
    FRED_API_KEY: str = os.getenv("FRED_API_KEY", "")
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    # SEC EDGAR requires a User-Agent header identifying the requester.
    EDGAR_USER_AGENT: str = os.getenv("EDGAR_USER_AGENT", "TcredData/0.1 contact@example.com")
    # Gmail IMAP: Meco newsletter ingest (gmail_ingest.py). Unset = silent no-op.
    GMAIL_ADDRESS: str = os.getenv("GMAIL_ADDRESS", "")
    GMAIL_APP_PASSWORD: str = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    GMAIL_MECO_LABEL: str = os.getenv("GMAIL_MECO_LABEL", "Meco")
    # The store (SQLite) this service owns: MONITOR_DB_PATH, else handoffs.toml, else
    # <monorepo>/tcred-data/data/monitor.db (the `tcred_store` hand-off).
    DB_PATH: Path = handoffs.path("tcred_store")
    CACHE_DIR: Path = DATA_DIR / "cache"
    # Control API (the dashboard's REFRESH buttons call it). Localhost only.
    SERVICE_HOST: str = os.getenv("TCRED_DATA_HOST", "127.0.0.1")
    SERVICE_PORT: int = int(os.getenv("TCRED_DATA_PORT", "8001"))


settings = Settings()
settings.CACHE_DIR.mkdir(parents=True, exist_ok=True)
