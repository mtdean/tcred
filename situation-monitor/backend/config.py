"""
backend/config.py — loads YAML configs and env vars.
"""

import os
import sys
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH)
else:
    # Remind the user how to set up credentials, then carry on with defaults.
    load_dotenv()  # fall back to a CWD search just in case
    print(
        "\n".join(
            [
                "",
                "  ┌─────────────────────────────────────────────────────────────┐",
                "  │  ⚠  No .env found — running without API credentials.          │",
                "  │                                                               │",
                "  │  News scoring, the AI digest, and FRED macro data will be     │",
                "  │  empty until you add keys. To fix:                            │",
                "  │                                                               │",
                "  │      cp .env.example .env                                     │",
                "  │      # then edit .env and set:                                │",
                          "  │      #   ANTHROPIC_API_KEY   (console.anthropic.com)           │",
                "  │      #   EDGAR_USER_AGENT    (e.g. <TCRED>/0.1 you@email.com)  │",
                "  └─────────────────────────────────────────────────────────────┘",
                "",
            ]
        ),
        file=sys.stderr,
    )

# Keys shared across the monorepo (FRED, SEC user agent, Anthropic, Gmail) live once in
# ~/.config/tcred/shared.env; .env above wins for anything set in both.
import handoffs  # monorepo package: pip install -e ../handoffs

handoffs.load_shared_env()

CONFIG_DIR = PROJECT_ROOT / "config"
# The data service's config (tcred-data/config): the dashboard reads its catalog sections (FRED series
# labels/cadences, market tickers, publisher tiers) read-only. TCRED_DATA_CONFIG_DIR overrides.
DATA_CONFIG_DIR = Path(os.getenv("TCRED_DATA_CONFIG_DIR") or handoffs.workspace() / "tcred-data" / "config")


def _yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=None)
def load_data_sources() -> dict:
    """The data service's data_sources.yaml overlaid with this dashboard's own dashboard.yaml."""
    return {**_yaml(DATA_CONFIG_DIR / "data_sources.yaml"), **_yaml(CONFIG_DIR / "dashboard.yaml")}


class Settings:
    FRED_API_KEY: str = os.getenv("FRED_API_KEY", "")
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")

    # SEC EDGAR requires a User-Agent header identifying the requester
    EDGAR_USER_AGENT: str = os.getenv(
        "EDGAR_USER_AGENT", "SituationMonitor/0.1 contact@example.com"
    )

    # Gmail IMAP — Meco newsletter ingest (data/gmail_ingest.py). Optional:
    # when unset, the ingest step is a silent no-op.
    GMAIL_ADDRESS: str = os.getenv("GMAIL_ADDRESS", "")
    GMAIL_APP_PASSWORD: str = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    GMAIL_MECO_LABEL: str = os.getenv("GMAIL_MECO_LABEL", "Meco")

    # Weekly briefing email (data/briefing_email.py) — sent over Gmail SMTP with
    # the same app password. Recipient defaults to GMAIL_ADDRESS; keep both in
    # .env (the repo is public). DASHBOARD_URL adds an "open in dashboard" link.
    BRIEFING_EMAIL_TO: str = os.getenv("BRIEFING_EMAIL_TO", "")
    DASHBOARD_URL: str = os.getenv("DASHBOARD_URL", "")

    # ntfy push alerts (data/alerts.py). Optional: no topic = alerts disabled.
    # The topic name is effectively a password — keep it unguessable.
    NTFY_TOPIC: str = os.getenv("NTFY_TOPIC", "")
    NTFY_SERVER: str = os.getenv("NTFY_SERVER", "https://ntfy.sh")

    CACHE_DIR: Path = Path(__file__).parent / "cache" / "store"
    # The store tcred-data writes (the `tcred_store` hand-off): MONITOR_DB_PATH, else
    # ~/.config/tcred/handoffs.toml, else <monorepo>/tcred-data/data/monitor.db.
    DB_PATH: Path = handoffs.path("tcred_store")
    # tcred-data's control API (REFRESH buttons, refresh endpoints). Localhost only.
    DATA_SERVICE_URL: str = os.getenv("TCRED_DATA_URL", "http://127.0.0.1:8001")

    def __post_init__(self):
        self.CACHE_DIR.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.CACHE_DIR.mkdir(parents=True, exist_ok=True)
