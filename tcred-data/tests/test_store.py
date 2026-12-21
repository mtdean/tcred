"""tcreddata.store: the enrichment queue reads and the store bootstrap."""
from __future__ import annotations

from tcreddata import store as db

NOW = "2026-05-29T12:00:00+00:00"

def _article(id_="a1", title="t", url="https://x/1", **overrides):
    base = {
        "id": id_,
        "feed_name": "Bloomberg Markets",
        "feed_category": "macro",
        "title": title,
        "snippet": "snippet",
        "url": url,
        "published_at": "2026-05-28T10:00:00+00:00",
        "fetched_at": NOW,
    }
    base.update(overrides)
    return base



def test_get_unscored_articles_excludes_scored(fresh_db):
    db.upsert_article(_article(id_="u1"))
    db.upsert_article(_article(id_="u2"))
    db.update_article_relevance("u1", 4, "[]")
    out = db.get_unscored_articles(limit=10)
    ids = {r["id"] for r in out}
    assert ids == {"u2"}


def test_init_db_meets_the_store_contract(fresh_db):
    from handoffs import store as contract
    assert contract.validate_store(db.DB_PATH) == []
