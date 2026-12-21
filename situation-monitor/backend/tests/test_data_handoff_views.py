"""Dashboard views over what tcred-data writes: article clusters on /articles and the source catalog
on /api/sources. The rows are seeded the way tcred-data writes them."""
from __future__ import annotations

import json

from cache import db
from tests import seed

NOW = "2026-05-29T12:00:00+00:00"


def _article(id_, title, feed_name, score, cluster=None, duplicate_of=None):
    seed.upsert_article({
        "id": id_, "feed_name": feed_name, "feed_category": "macro", "title": title, "snippet": "x",
        "url": f"https://x/{id_}", "published_at": NOW, "fetched_at": NOW,
    })
    seed.update_article_relevance(id_, score, "[]")
    with db.get_conn() as conn:
        conn.execute("UPDATE articles SET cluster_id = ?, duplicate_of = ? WHERE id = ?",
                     (cluster, duplicate_of, id_))


class TestArticlesDuplicates:
    def _seed_cluster(self):
        # tcred-data's article_dedup clusters these two (same story, two publishers).
        _article("a", "Fed Holds Rates Steady Amid Inflation Pressures", "Reuters", 5, cluster="c1")
        _article("b", "Fed Holds Rates Steady Amid Inflation Concerns", "WSJ", 4, cluster="c1", duplicate_of="a")

    def test_excludes_duplicates_by_default(self, api_client, fresh_db):
        self._seed_cluster()
        items = api_client.get("/api/articles?min_score=4").json()["items"]
        assert {a["id"] for a in items} == {"a"}
        primary = items[0]
        assert primary["n_sources"] == 2
        assert primary["other_sources"] == ["WSJ"]

    def test_include_duplicates_returns_all(self, api_client, fresh_db):
        self._seed_cluster()
        items = api_client.get("/api/articles?min_score=4&include_duplicates=true").json()["items"]
        assert {a["id"] for a in items} == {"a", "b"}


def test_sources_route_reads_catalog_and_last_run(api_client, fresh_db):
    spec = {"id": "demo_src", "label": "Demo", "description": "", "origin": "demo.py", "enabled": True,
            "every_hours": 24, "panel": {"title": "Demo", "subtitle": "", "unit": "pct", "decimals": 1,
                                         "frequency": "monthly",
                                         "series": [{"series_id": "DEMO_A", "name": "A"}]}}
    with db.get_conn() as conn:
        conn.execute("INSERT INTO source_catalog (id, spec, updated_at) VALUES (?, ?, ?)",
                     ("demo_src", json.dumps(spec), NOW))
    run_id = db.start_job_run("demo_src", triggered_by="manual")
    db.finish_job_run(run_id, "success", rows_ingested=7)
    (row,) = api_client.get("/api/sources").json()["sources"]
    assert row["id"] == "demo_src" and row["origin"] == "demo.py"
    assert row["panel"]["series"] == [{"series_id": "DEMO_A", "name": "A"}]
    assert row["last_run"]["rows_ingested"] == 7
