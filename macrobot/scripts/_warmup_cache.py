"""One-shot FRED cache warm-up for the notebook generators.

Fetches a defined set of (series_id, start) pairs with a 1-second sleep
between requests to stay clear of the FRED rate limit. After this runs once,
every notebook generator can build fully offline against `data/cache/`.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

if not os.environ.get("FRED_API_KEY"):
    env = (REPO / ".env").read_text().strip()
    for line in env.splitlines():
        if line.startswith("FRED_API_KEY="):
            os.environ["FRED_API_KEY"] = line.split("=", 1)[1].strip()
            break

from macrobot.data.fred import FredSource  # noqa: E402 (after sys.path setup)

# (series_id, start) — `None` means no start, just whatever FRED returns.
PAIRS: list[tuple[str, date | None]] = [
    # Sahm / unemployment rule
    ("UNRATE", None),
    ("USREC",  None),
    # NFCI family — already cached but listed for safety
    ("NFCI", None), ("ANFCI", None), ("NFCIRISK", None),
    # Yield-curve probit
    ("T10Y3M", None),
    # EBP controls
    ("FEDFUNDS", None), ("CPIAUCSL", None),
    # AP — macro panel + CMT at consistent start
    ("INDPRO",   date(1990, 1, 1)),
    ("CPIAUCSL", date(1990, 1, 1)),
    ("DGS1MO",   date(1990, 1, 1)),  # already cached
    ("DGS3MO",   date(1990, 1, 1)),
    ("DGS6MO",   date(1990, 1, 1)),
    ("DGS1",     date(1990, 1, 1)),
    ("DGS2",     date(1990, 1, 1)),
    ("DGS3",     date(1990, 1, 1)),
    ("DGS5",     date(1990, 1, 1)),
    ("DGS7",     date(1990, 1, 1)),
    ("DGS10",    date(1990, 1, 1)),
    # Wu-Xia shadow — FRED no longer hosts WUXIASHADOWRATE; skip (handled in notebook).
    # BVAR / DFM core panel — minimal viable set
    ("GDPC1",    None),
    ("BAA",      None),
    ("HOUST",    None),
    ("PAYEMS",   None),
    ("PCEPI",    None),
]


def main() -> None:
    fred = FredSource()
    for sid, start in PAIRS:
        path = fred._cache_path(sid, start, None, None)
        if path.exists():
            print(f"  cached   {sid:12s} start={start}")
            continue
        print(f"  fetching {sid:12s} start={start} ...", end=" ", flush=True)
        try:
            fred.get_series(sid, start=start)
            print("ok")
        except Exception as e:
            print(f"FAIL: {type(e).__name__}: {str(e)[:80]}")
        time.sleep(1.2)


if __name__ == "__main__":
    main()
