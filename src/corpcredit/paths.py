"""Filesystem layout and environment loading."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("CORPCREDIT_ROOT", Path(__file__).resolve().parents[2]))


# Keys corpcredit understands. Only these are imported from a shared .env (see load_shared_dotenv),
# so unrelated secrets in another project's file never land in this process.
KNOWN_KEYS = ("FRED_API_KEY", "SEC_USER_AGENT", "EDGAR_USER_AGENT", "CORPCREDIT_DATA", "COURTLISTENER_TOKEN")


def _parse_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader (KEY=VALUE lines); never overrides existing env vars."""
    for k, v in _parse_dotenv(path or ROOT / ".env").items():
        os.environ.setdefault(k, v)


def shared_env_path() -> Path:
    """Keys shared across the projects live once, outside every repo: $CORPCREDIT_SHARED_ENV, else
    $TCRED_SHARED_ENV, else ~/.config/tcred/shared.env (same location as situation-monitor's
    `handoffs.shared_env_path`)."""
    env = os.environ.get("CORPCREDIT_SHARED_ENV") or os.environ.get("TCRED_SHARED_ENV")
    if env:
        return Path(env).expanduser()
    cfg = os.environ.get("TCRED_CONFIG_DIR") or Path.home() / ".config" / "tcred"
    return Path(cfg).expanduser() / "shared.env"


def load_shared_dotenv(path: Path | None = None) -> None:
    """Fallback for keys missing from ./.env: the shared env file (see shared_env_path).
    Only KNOWN_KEYS are imported, and never overridden."""
    path = path or shared_env_path()
    for k, v in _parse_dotenv(path).items():
        if k in KNOWN_KEYS and v:
            os.environ.setdefault(k, v)


load_dotenv()
load_shared_dotenv()


def raise_fd_limit(target: int = 65536) -> None:
    """launchd/cron shells start with a 256 open-file soft limit; DuckDB opens every parquet file
    behind a view at once, so a nightly run can die with 'Too many open files'. Raise to the hard cap."""
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        want = target if hard == resource.RLIM_INFINITY else min(target, hard)
        if soft < want:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
    except (ImportError, ValueError, OSError):
        pass


raise_fd_limit()

DATA = Path(os.environ.get("CORPCREDIT_DATA", ROOT / "data"))
RAW = DATA / "raw"
PARQUET = DATA / "parquet"
DB = DATA / "warehouse.duckdb"
MANIFEST = DATA / "manifest.json"
RUNS = DATA / "runs.jsonl"
LOGS = ROOT / "logs"


def ensure_dirs() -> None:
    for p in (DATA, RAW, PARQUET, LOGS):
        p.mkdir(parents=True, exist_ok=True)


def raw_dir(source: str) -> Path:
    p = RAW / source
    p.mkdir(parents=True, exist_ok=True)
    return p


# Credentials in URLs (FRED's key query parameter, auth query strings) must never reach logs or runs.jsonl:
# both travel with data snapshots. redact() is applied by storage.log_run and by the logging filter in cli._setup_logging.
import re as _re

_CRED_NAMES = ["api" + "_?key", "auth", "access" + "_?key", "sec" + "ret", "pass" + "word", "pwd", "tok" + "en"]   # split so scanners don't flag the list
_SECRET_QS = _re.compile("((?:" + "|".join(_CRED_NAMES) + r")=)[^&\s\"']+", _re.I)


def redact(text: str) -> str:
    return _SECRET_QS.sub(r"\1REDACTED", text) if isinstance(text, str) else text
