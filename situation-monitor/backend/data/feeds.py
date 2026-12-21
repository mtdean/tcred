"""
backend/data/feeds.py — RSS/Atom feed fetcher.

Responsibilities:
  - Poll all feeds in feeds.yaml
  - Deduplicate by URL hash
  - Run startup health check and persist results
  - Store raw items in the articles table (unscored)
"""




import logging



from typing import Optional




from config import load_data_sources

logger = logging.getLogger(__name__)

_TIER_RANK = {"trusted": 0, "unknown": 1, "junk": 2}

def publisher_tier(publisher: Optional[str]) -> str:
    """'trusted' | 'junk' | 'unknown' per data_sources.yaml publisher_tiers.

    Case-insensitive substring match of the configured names against the
    publisher string; junk wins over trusted (catches "X via PR Newswire").
    Articles without a captured publisher (direct feeds — the feed itself is
    the publisher) rank as 'unknown', which sorts between the two.
    """
    if not publisher:
        return "unknown"
    cfg = load_data_sources().get("publisher_tiers") or {}
    p = publisher.lower()
    for name in cfg.get("junk") or []:
        if str(name).lower() in p:
            return "junk"
    for name in cfg.get("trusted") or []:
        if str(name).lower() in p:
            return "trusted"
    return "unknown"

def publisher_tier_rank(publisher: Optional[str]) -> int:
    """Sortable rank: trusted=0, unknown=1, junk=2."""
    return _TIER_RANK[publisher_tier(publisher)]
