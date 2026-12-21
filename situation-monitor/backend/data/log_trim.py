"""
backend/data/log_trim.py — keep launchd's stdout/stderr logs bounded.

monitor.log is written by Python's logging and rotates itself (main.py). But
logs/server.out.log and logs/server.err.log are plain files launchd opened for
the process — nothing rotates them, and they grow forever (~28 MB in six
months). launchd holds them O_APPEND, so shrinking a file in place is safe:
the next write still lands at the (new) end. This keeps the tail of any file
over the cap, and runs from the nightly backup job.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
TRIMMED_LOGS = ("server.out.log", "server.err.log", "publish.log")
MAX_BYTES = 10 * 1024 * 1024    # trim once a file passes this…
KEEP_BYTES = 2 * 1024 * 1024    # …down to its most recent this-much


def trim_log(path: Path, max_bytes: int = MAX_BYTES, keep_bytes: int = KEEP_BYTES) -> int:
    """Trim `path` to its last `keep_bytes` if it exceeds `max_bytes`.
    Returns bytes freed (0 when untouched or missing)."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return 0
    if size <= max_bytes:
        return 0
    with open(path, "r+b") as f:
        f.seek(size - keep_bytes)
        tail = f.read()
        # Start on a line boundary so the first kept line isn't a fragment.
        nl = tail.find(b"\n")
        if nl != -1:
            tail = tail[nl + 1:]
        f.seek(0)
        f.write(tail)
        f.truncate()
    return size - len(tail)


def trim_logs(log_dir: Path | None = None) -> int:
    """Trim every launchd-owned log. Returns total bytes freed."""
    freed = 0
    for name in TRIMMED_LOGS:
        try:
            freed += trim_log((log_dir or LOG_DIR) / name)
        except OSError as e:
            logger.warning("log trim: %s: %s", name, e)
    if freed:
        logger.info("Log trim: freed %.1f MB", freed / 1_048_576)
    return freed
