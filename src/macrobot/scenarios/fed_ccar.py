"""Ingest the Federal Reserve's published CCAR / DFAST supervisory scenarios.

The Fed publishes its annual stress-test scenarios at
https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-{year}.htm as a small
set of CSVs (Baseline, Adverse, Severely Adverse — each split into Domestic and
International). This module downloads the **Domestic** macro CSVs (the only piece
our SW / ACM / EBP models consume), caches them under `SETTINGS.cache_dir`, and
returns a `macrobot.scenarios.Scenario` with observable columns named exactly the
way `scenarios/ccar.py` expects (`gdp_growth`, `inflation`, `ffr`, `y_3m`, `y_120m`,
`bbb_spread`).

Unit conversions vs the Fed's published units:

    Fed column                       → internal       conversion
    ----------                       ----------       ----------
    Real GDP growth (SAAR %)         → gdp_growth     /4   (SAAR → q-o-q %)
    CPI inflation rate (annual %)    → inflation      /4   (annual → quarterly %)
    3-month Treasury rate (annual %) → ffr            /4   (annual → quarterly %)
    3-month Treasury rate (annual %) → y_3m           pass-through (annualized %)
    10-year Treasury yield (annual%) → y_120m         pass-through (annualized %)
    BBB corporate yield (annual %)   → bbb_spread     subtract 10y T → spread (pp)

The BBB column is published as a *yield* (≈ 10y BBB IG corporate); subtracting the
10-year Treasury yield gives the BBB-Treasury OAS-style spread that the EBP probit
consumes as its `ebp` predictor (a defensible upper bound on the GZ EBP itself —
default-risk compensation tends to rise alongside the residual under stress).

Network access goes through `requests` with a browser User-Agent (the `federalreserve.gov`
host returns HTTP 403 to urllib's default UA). Pass `cache_dir=` to override the cache
location, or pass `local_path=` to skip the download entirely (useful for tests).
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from macrobot.config import SETTINGS
from macrobot.scenarios.base import ObservablePath, Scenario

CCAR_SCENARIOS: dict[str, str] = {
    "baseline": "Supervisory_Baseline",
    "severely_adverse": "Supervisory_Severely_Adverse",
    "adverse": "Supervisory_Adverse",
}

FED_URL_TEMPLATE = (
    "https://www.federalreserve.gov/supervisionreg/files/"
    "{year}_Final_{tag}_Domestic.csv"
)

# Fed column name → (internal name, conversion lambda)
# Each lambda takes the full Fed-row DataFrame (so the BBB-spread row can reference
# the 10y Treasury yield) and returns the per-row converted value.
_FED_TO_INTERNAL: dict[str, tuple[str, str]] = {
    "Real GDP growth": ("gdp_growth", "div4"),
    "CPI inflation rate": ("inflation", "div4"),
    "3-month Treasury rate": ("ffr", "div4"),       # SW short-rate (quarterly %)
}
# Pass-through (already annualized %)
_FED_PASSTHROUGH: dict[str, str] = {
    "3-month Treasury rate": "y_3m",
    "10-year Treasury yield": "y_120m",
}


def _cache_path(year: int, scenario: str, cache_dir: Path) -> Path:
    return cache_dir / f"fed_ccar_{year}_{scenario}.csv"


def _download_csv(url: str, cache: Path) -> pd.DataFrame:
    """GET `url` with a browser UA, cache to `cache`, return the parsed CSV."""
    import requests

    if cache.exists():
        return pd.read_csv(cache)
    resp = requests.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (macrobot CCAR ingest)"},
        timeout=60,
    )
    resp.raise_for_status()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(resp.content)
    return pd.read_csv(io.BytesIO(resp.content))


def _parse_quarter(s: str) -> pd.Timestamp:
    """`"2026 Q1"` → `Timestamp("2026-03-31")` (quarter-end)."""
    parts = s.strip().split()
    year, q = int(parts[0]), int(parts[1][1])
    return pd.Timestamp(f"{year}-{3 * q:02d}-01") + pd.offsets.QuarterEnd(0)


def load_fed_ccar(
    scenario: str = "severely_adverse",
    *,
    year: int = 2026,
    local_path: str | Path | None = None,
    cache_dir: Path | None = None,
) -> Scenario:
    """Load a Fed CCAR/DFAST `scenario` as a `macrobot.scenarios.Scenario`.

    Args:
        scenario: one of `"baseline"`, `"severely_adverse"`, `"adverse"`. (The Fed
            does not always publish `"adverse"` — it was dropped in some recent
            cycles; if requested and missing the call will surface the 404.)
        year: stress-test cycle year (file naming is `{year}_Final_*_Domestic.csv`).
        local_path: skip the download and parse this CSV instead (the schema is
            identical to the Fed's published file). Mostly for offline tests.
        cache_dir: override the default `SETTINGS.cache_dir`. Files cache as
            `fed_ccar_{year}_{scenario}.csv`.

    Returns a `Scenario` whose `observables` carry the six columns
    `{gdp_growth, inflation, ffr, y_3m, y_120m, bbb_spread}` ready for
    `scenarios.ccar.run_ccar_scenario`, indexed by scenario step (1..H).
    """
    if scenario not in CCAR_SCENARIOS:
        raise ValueError(
            f"unknown scenario {scenario!r}; choose from {list(CCAR_SCENARIOS)}"
        )
    cache_dir = cache_dir or SETTINGS.cache_dir

    if local_path is not None:
        raw = pd.read_csv(local_path)
    else:
        cache = _cache_path(year, scenario, cache_dir)
        tag = CCAR_SCENARIOS[scenario]
        url = FED_URL_TEMPLATE.format(year=year, tag=tag)
        raw = _download_csv(url, cache)

    # Normalize column names: strip trailing "(Level)" / extra whitespace.
    raw = raw.rename(columns=lambda c: c.strip())
    raw["Date"] = raw["Date"].map(_parse_quarter)
    raw = raw.set_index("Date").sort_index()

    # Build internal observable frame.
    out = pd.DataFrame(index=raw.index)
    for fed_col, (internal_col, conv) in _FED_TO_INTERNAL.items():
        if fed_col not in raw.columns:
            continue
        if conv == "div4":
            out[internal_col] = raw[fed_col].astype(float) / 4.0
        else:                                                # pragma: no cover
            raise ValueError(f"unknown conversion {conv!r}")

    for fed_col, internal_col in _FED_PASSTHROUGH.items():
        if fed_col in raw.columns:
            out[internal_col] = raw[fed_col].astype(float)

    if "BBB corporate yield" in raw.columns and "10-year Treasury yield" in raw.columns:
        out["bbb_spread"] = (
            raw["BBB corporate yield"].astype(float)
            - raw["10-year Treasury yield"].astype(float)
        )

    # Re-index to scenario step (1..H) for the engine.
    out.index = pd.RangeIndex(1, len(out) + 1, name="step")

    return Scenario(
        name=f"fed_ccar_{year}_{scenario}",
        observables=ObservablePath(frame=out),
        metadata={
            "source": "federalreserve.gov" if local_path is None else str(local_path),
            "year": year,
            "scenario": scenario,
            "horizon_q": len(out),
            "raw_columns": list(raw.columns),
        },
    )


def load_fed_ccar_all(year: int = 2026, *, cache_dir: Path | None = None) -> dict[str, Scenario]:
    """Convenience: load every available Fed scenario for `year`.

    Skips any scenario whose CSV is missing (e.g. the Fed dropped `Adverse` in
    several recent cycles) so a partial set still returns successfully.
    """
    import requests

    out: dict[str, Scenario] = {}
    for s in CCAR_SCENARIOS:
        try:
            out[s] = load_fed_ccar(s, year=year, cache_dir=cache_dir)
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                continue
            raise
    return out


__all__ = ["CCAR_SCENARIOS", "load_fed_ccar", "load_fed_ccar_all"]
