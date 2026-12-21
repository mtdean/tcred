"""
Cover data/regulatory.py — Federal Register + agency RSS ingest and Claude
scoring.

Strategy:
  * Pure helpers (`_rss_id`, `_rss_pub_date`, `_build_user_prompt`).
  * `fetch_regulatory_actions` end-to-end: stub Federal Register JSON for each
    configured agency + monkeypatch the RSS parser to return canned entries.
  * `score_regulatory_actions` with the Claude client mocked.
  * `get_regulatory_actions` query helper seeded directly via SQL.
"""

from __future__ import annotations


from datetime import datetime, timedelta


from cache import db

from data import regulatory as reg

NOW = "2026-05-29T12:00:00+00:00"

# ─── _rss_pub_date ────────────────────────────────────────────────────────────
class _FakeEntry(dict):
    """feedparser entries support both attribute and dict access."""
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

# ─── fetch_regulatory_actions — Federal Register path ────────────────────────
def _fr_response(docs: list[dict]) -> dict:
    return {"results": docs}

# ─── score_regulatory_actions ─────────────────────────────────────────────────
def _seed_unscored(id_: str, agency: str = "CFPB", title: str = "t",
                   pub: str = "2026-05-20") -> None:
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO regulatory_actions(id, agency, action_type, title, "
            "publication_date, fetched_at) VALUES(?, ?, 'RULE', ?, ?, ?)",
            (id_, agency, title, pub, NOW),
        )

# ─── get_regulatory_actions ──────────────────────────────────────────────────
def _seed_action(id_: str, agency: str, action_type: str,
                 pub: str, score=None) -> None:
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO regulatory_actions(id, agency, action_type, title, "
            "publication_date, relevance_score, fetched_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (id_, agency, action_type, f"title-{id_}", pub, score, NOW),
        )

class TestGetRegulatoryActions:
    def test_empty_returns_empty_list(self, fresh_db):
        assert reg.get_regulatory_actions() == []

    def test_returns_unscored_rows(self, fresh_db):
        today = datetime.now().strftime("%Y-%m-%d")
        _seed_action("a1", "CFPB", "RULE", today, score=None)
        out = reg.get_regulatory_actions(min_score=4)
        # NULL score → should still be returned regardless of min_score.
        assert {r["id"] for r in out} == {"a1"}

    def test_filters_below_min_score(self, fresh_db):
        today = datetime.now().strftime("%Y-%m-%d")
        _seed_action("low", "CFPB", "RULE", today, score=2)
        _seed_action("high", "CFPB", "RULE", today, score=5)
        out = reg.get_regulatory_actions(min_score=4)
        assert {r["id"] for r in out} == {"high"}

    def test_filters_by_agency(self, fresh_db):
        today = datetime.now().strftime("%Y-%m-%d")
        _seed_action("c1", "CFPB", "RULE", today, score=5)
        _seed_action("o1", "OCC", "RULE", today, score=5)
        out = reg.get_regulatory_actions(agency="CFPB")
        assert {r["id"] for r in out} == {"c1"}

    def test_filters_by_action_type(self, fresh_db):
        today = datetime.now().strftime("%Y-%m-%d")
        _seed_action("r1", "CFPB", "RULE", today, score=5)
        _seed_action("p1", "CFPB", "PRESS_RELEASE", today, score=5)
        out = reg.get_regulatory_actions(action_type="PRESS_RELEASE")
        assert {r["id"] for r in out} == {"p1"}

    def test_filters_outside_days_back_window(self, fresh_db):
        recent = datetime.now().strftime("%Y-%m-%d")
        old = (datetime.now() - timedelta(days=200)).strftime("%Y-%m-%d")
        _seed_action("recent", "CFPB", "RULE", recent, score=5)
        _seed_action("old", "CFPB", "RULE", old, score=5)
        out = reg.get_regulatory_actions(days_back=90)
        assert {r["id"] for r in out} == {"recent"}

    def test_null_publication_date_still_included(self, fresh_db):
        with db.get_conn() as conn:
            conn.execute(
                "INSERT INTO regulatory_actions(id, agency, action_type, "
                "title, publication_date, fetched_at) "
                "VALUES('np', 'CFPB', 'RULE', 't', NULL, ?)",
                (NOW,),
            )
        out = reg.get_regulatory_actions()
        assert {r["id"] for r in out} == {"np"}

    def test_limit_caps_results(self, fresh_db):
        today = datetime.now().strftime("%Y-%m-%d")
        for i in range(5):
            _seed_action(f"a{i}", "CFPB", "RULE", today, score=5)
        out = reg.get_regulatory_actions(limit=2)
        assert len(out) == 2
