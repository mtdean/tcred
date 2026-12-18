"""Wu-Xia shadow federal funds rate, from the Atlanta Fed's published workbook.

The series left FRED (`WUXIASHADOWRATE`); the Atlanta Fed still hosts the
monthly workbook (1990-01 to 2022-02, when the Fed lifted off the lower bound
and the authors stopped updating it). Columns: date, effective federal funds
rate, shadow rate (% p.a., last business day of month). Cached under
`data/cache/wu_xia/` and refreshed weekly; a failed refresh serves the cache.
"""
from __future__ import annotations

import io
import time
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS

URL = ("https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/"
       "data/wu-xia-shadow-federal-funds-rate/WuXiaShadowRate.xlsx")


def parse_workbook(raw: bytes) -> pd.Series:
    """Workbook bytes → month-end shadow-rate series (%)."""
    df = pd.read_excel(io.BytesIO(raw), header=None, skiprows=1).iloc[:, :3]
    df.columns = ["date", "effr", "shadow"]
    df = df.dropna(subset=["date", "shadow"])
    idx = pd.DatetimeIndex(pd.to_datetime(df["date"])) + pd.offsets.MonthEnd(0)
    return pd.Series(df["shadow"].astype(float).to_numpy(), index=idx, name="shadow")


def load_shadow_rate(cache_dir: Path | None = None, ttl_hours: float = 24.0 * 7) -> pd.Series:
    """The published Wu-Xia shadow rate (month-end index)."""
    d = (cache_dir or SETTINGS.cache_dir) / "wu_xia"
    d.mkdir(parents=True, exist_ok=True)
    path = d / "WuXiaShadowRate.xlsx"
    stale = not path.exists() or (time.time() - path.stat().st_mtime) / 3600.0 > ttl_hours
    if stale:
        try:
            import requests

            resp = requests.get(URL, timeout=60,
                                headers={"User-Agent": "Mozilla/5.0 (macrobot research)"})
            if resp.status_code == 200 and resp.content.startswith(b"PK"):
                path.write_bytes(resp.content)
        except Exception:
            if not path.exists():
                raise
    if not path.exists():
        raise FileNotFoundError("Wu-Xia shadow-rate workbook could not be fetched.")
    return parse_workbook(path.read_bytes())
