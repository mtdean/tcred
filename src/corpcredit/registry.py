"""All known sources. Add a module under sources/ and list its class here."""
from __future__ import annotations

from .sources.base import Source

_CLASSES: list[type[Source]] = []


def register(cls: type[Source]) -> type[Source]:
    _CLASSES.append(cls)
    return cls


def _load() -> None:
    # import for side effect: each module decorates its Source with @register
    from .sources import fred, bdc, refs, sba, fdic, nport, nrsro_ex1, ssbci, mslp, exim, cdfi, etf_holdings, edgar_events, edgar_revolvers, edgar_fundamentals, edgar_sic, edgar_debt, edgar_plans, dfast, edgar_petition, courtlistener_bk, fjc_bankruptcy, edgar_covenants, rating_history, census_bds, snc, ct_ucc, warn, courtlistener_cases  # noqa: F401


_instances: dict[str, Source] | None = None


def all_sources() -> list[Source]:
    global _instances
    if _instances is None:
        _load()
        _instances = {c.name: c() for c in _CLASSES}
    return list(_instances.values())


def get(name: str) -> Source:
    for s in all_sources():
        if s.name == name:
            return s
    raise SystemExit(f"unknown source '{name}'. known: {', '.join(s.name for s in all_sources())}")
