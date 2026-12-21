"""
Cover the day-to-day usability layer: article triage (read/saved state, bulk
mark-read, counts), the Home "what changed" engine + pins (data/movers.py),
watchlist new-hits, dataset freshness and log trimming.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from cache import db
from data import movers

NOW = datetime.now(timezone.utc)
ISO = NOW.isoformat()


def _article(id_, title="t", score=4, category="macro", fetched_at=None, **kw):
    db.upsert_article({
        "id": id_, "feed_name": "Bloomberg", "feed_category": category,
        "title": title, "snippet": "s", "url": f"https://x/{id_}",
        "published_at": fetched_at or ISO, "fetched_at": fetched_at or ISO,
        "source_type": "news", **kw,
    })
    db.update_article_relevance(id_, score, json.dumps([]))


def _metric(series_id, d, value, category="rates"):
    db.upsert_metric({
        "series_id": series_id, "label": series_id, "category": category,
        "date": d, "value": value, "fetched_at": ISO,
    })


# ─── triage ──────────────────────────────────────────────────────────────────
class TestTriage:
    def test_views_and_counts(self, api_client):
        for i in range(4):
            _article(f"a{i}")
        _article("low", score=2)

        assert api_client.post("/api/articles/a0/state", json={"is_read": True}).status_code == 200
        assert api_client.post("/api/articles/a1/state", json={"is_saved": True}).status_code == 200

        ids = lambda view: {  # noqa: E731
            a["id"] for a in api_client.get(f"/api/articles?view={view}").json()["items"]
        }
        assert ids("all") == {"a0", "a1", "a2", "a3"}
        assert ids("unread") == {"a1", "a2", "a3"}
        assert ids("saved") == {"a1"}

        counts = api_client.get("/api/articles/counts").json()
        assert counts == {"total": 4, "unread": 3, "saved": 1}

    def test_state_is_reversible_and_validated(self, api_client):
        _article("a")
        api_client.post("/api/articles/a/state", json={"is_read": True, "is_saved": True})
        row = api_client.get("/api/articles").json()["items"][0]
        assert (row["is_read"], row["is_saved"]) == (1, 1)
        api_client.post("/api/articles/a/state", json={"is_read": False})
        row = api_client.get("/api/articles").json()["items"][0]
        assert (row["is_read"], row["is_saved"]) == (0, 1)

        assert api_client.post("/api/articles/a/state", json={}).status_code == 422
        assert api_client.post("/api/articles/nope/state", json={"is_read": True}).status_code == 404

    def test_mark_all_read_respects_filter_and_cutoff(self, api_client):
        old = (NOW - timedelta(hours=2)).isoformat()
        _article("m1", category="macro", fetched_at=old)
        _article("c1", category="credit", fetched_at=old)
        _article("m_new", category="macro", fetched_at=ISO)

        cutoff = (NOW - timedelta(hours=1)).isoformat()
        r = api_client.post(
            "/api/articles/mark-read", json={"category": "macro", "before": cutoff}
        )
        assert r.json() == {"marked": 1}
        unread = {a["id"] for a in api_client.get("/api/articles?view=unread").json()["items"]}
        assert unread == {"c1", "m_new"}  # other category + arrived after cutoff

    def test_mark_read_by_ids(self, api_client):
        _article("x"); _article("y")
        assert api_client.post("/api/articles/mark-read", json={"ids": ["x"]}).json() == {"marked": 1}
        assert api_client.get("/api/articles/counts").json()["unread"] == 1


# ─── movers ──────────────────────────────────────────────────────────────────
def _seed_daily(series_id, last_change, category="rates", n=40):
    """n quiet business days ending yesterday, then `last_change` on the last."""
    d = date.today() - timedelta(days=1)
    days = []
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    v = 4.0
    for i, day in enumerate(days):
        v += last_change if i == len(days) - 1 else (0.01 if i % 2 else -0.01)
        _metric(series_id, day.isoformat(), v, category)


class TestMovers:
    def test_ranks_by_surprise_and_skips_quiet_and_stale(self, fresh_db):
        movers.clear_cache()
        _seed_daily("BIG", 0.30)
        _seed_daily("SMALL", 0.012)
        # A monthly series whose latest print is months old is not "new".
        for m in range(1, 9):
            _metric("OLD", f"2025-{m:02d}-01", float(m), "labor")
        # Forecast snapshots never count, however large the jump.
        _seed_daily("MACRO_ENS_X", 5.0, category="macro_forecasts")

        out = movers.compute_movers()
        ids = [m["series_id"] for m in out["metrics"]]
        assert ids[0] == "BIG"
        assert "OLD" not in ids and "MACRO_ENS_X" not in ids
        big = out["metrics"][0]
        assert big["change_kind"] == "bp" and abs(big["change"] - 0.30) < 1e-9
        assert big["z"] > 10 and big["route"] == "/macro?cat=rates"
        assert len(big["spark"]) == 40

    def test_new_print_detected_after_seed(self, fresh_db):
        movers.clear_cache()
        for m in range(1, 13):
            _metric("MONTHLY", f"2024-{m:02d}-01", 5.0 + (m % 3) * 0.1, "labor")
        for m in range(1, 12):
            _metric("MONTHLY", f"2025-{m:02d}-01", 5.0 + (m % 3) * 0.1, "labor")
        assert movers.compute_movers()["metrics"] == []       # seeded: nothing new

        _metric("MONTHLY", "2025-12-01", 7.5, "labor")        # a release lands
        movers.clear_cache()
        out = movers.compute_movers()
        assert [m["series_id"] for m in out["metrics"]] == ["MONTHLY"]
        assert movers.record_prints() == 0                    # idempotent

    def test_category_cap(self, fresh_db):
        movers.clear_cache()
        for i in range(6):
            _seed_daily(f"DGS{i}", 0.2 + i * 0.01)
        assert len(movers.compute_movers()["metrics"]) == 3

    def test_since_cutoff_skips_weekend(self):
        monday = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)
        assert movers.since_cutoff(monday).date() == date(2026, 11, 27)

    def test_pins_roundtrip(self, api_client):
        movers.clear_cache()
        _seed_daily("DGS10", 0.05)
        r = api_client.put("/api/pins", json={"series_ids": ["DGS10", "DGS10", "NOPE"]})
        assert r.json()["series_ids"] == ["DGS10", "NOPE"]
        got = api_client.get("/api/pins").json()
        assert [s["series_id"] for s in got["series"]] == ["DGS10"]  # unknown dropped
        assert api_client.get("/api/series/summary?ids=DGS10").json()["series"][0]["value"]

    def test_abs_deal_event(self, api_client):
        movers.clear_cache()
        today = date.today().isoformat()
        for cls, bps in (("A-2", 66.0), ("C", 160.0)):
            db.upsert_abs_pricing_tranche({
                "accession_no": "acc1", "deal_name": "Carvana 2026-P4", "issuer": "Carvana",
                "segment": "subprime_auto", "pricing_date": today, "class_name": cls,
                "rating": None, "wal": None, "benchmark": "I-CRV", "spread_bps": bps,
                "coupon": None, "url": "https://sec.gov/x", "fetched_at": ISO,
            })
        ev = api_client.get("/api/movers").json()["events"]
        assert ev[0]["kind"] == "abs_deal"
        assert "A-2 +66 to C +160 vs I-CRV" in ev[0]["detail"]


# ─── watchlist hits ──────────────────────────────────────────────────────────
class TestWatchlistHits:
    def test_recent_unread_hits_only(self, api_client):
        from data import watchlists

        wl = watchlists.create_watchlist({"name": "Carvana", "keywords": ["Carvana"]})
        _article("new", title="Carvana prices subprime auto ABS")
        _article("read", title="Carvana earnings beat")
        _article("stale", title="Carvana something old",
                 fetched_at=(NOW - timedelta(days=10)).isoformat())
        _article("other", title="Shares of carvanaesque co")   # word-boundary miss
        db.set_article_state("read", is_read=True)

        hits = api_client.get("/api/watchlists/hits").json()["hits"]
        assert len(hits) == 1 and hits[0]["watchlist"]["id"] == wl["id"]
        assert [a["id"] for a in hits[0]["articles"]] == ["new"]

        # Rejected by the entity check → drops out.
        db.upsert_watchlist_verification({
            "watchlist_id": wl["id"], "article_id": "new", "verdict": "reject",
            "reason": "promo", "verified_at": ISO,
        })
        assert api_client.get("/api/watchlists/hits").json()["hits"] == []

    def test_brief_section(self, fresh_db):
        from data import watchlists

        assert watchlists.brief_section(verify=False) == ""
        watchlists.create_watchlist({"name": "Auto ABS", "keywords": ["subprime auto"]})
        _article("a", title="Subprime auto delinquencies climb")
        text = watchlists.brief_section(verify=False)
        assert text.startswith("WATCHLISTS") and "Auto ABS — 1 news" in text
        assert "Subprime auto delinquencies climb" in text


# ─── freshness + ops ─────────────────────────────────────────────────────────
class TestFreshnessAndOps:
    def test_dataset_freshness_reads_the_data(self, api_client):
        _article("a")
        ds = {d["key"]: d for d in api_client.get("/api/freshness").json()["datasets"]}
        assert ds["articles"]["status"] == "fresh" and ds["articles"]["rows"] == 1
        assert ds["abs_pricing"]["status"] == "missing"
        assert ds["kbra_presales"]["manual"] is True

    def test_edgar_job_stamps_abs_keys(self, fresh_db):
        from data import scheduler

        scheduler._instrument("edgar", lambda: 3)()
        assert db.get_meta("last_abs_pricing_refresh")
        assert db.get_meta("last_abs_424b5_refresh")

    def test_trim_log_keeps_tail_on_line_boundary(self, tmp_path):
        from data.log_trim import trim_log

        p = tmp_path / "server.err.log"
        p.write_text("".join(f"line {i:06d}\n" for i in range(2000)))
        size = p.stat().st_size
        assert trim_log(p, max_bytes=size + 1) == 0            # under the cap
        freed = trim_log(p, max_bytes=1000, keep_bytes=500)
        lines = p.read_text().splitlines()
        assert freed > 0 and p.stat().st_size <= 500
        assert lines[-1] == "line 001999" and lines[0].startswith("line 00")
        assert all(len(ln) == 11 for ln in lines)              # no fragment


class TestTriageBaseline:
    def test_marks_old_backlog_read_once(self, fresh_db):
        old = (NOW - timedelta(days=30)).isoformat()
        _article("old", fetched_at=old)
        _article("recent")
        with db.get_conn() as conn:
            conn.execute("DELETE FROM meta WHERE key = ?", (db.TRIAGE_BASELINE_KEY,))
            db._triage_baseline(conn)
            state = dict(conn.execute("SELECT id, is_read FROM articles").fetchall())
            assert state == {"old": 1, "recent": 0}
            # Second run is a no-op: a later-arriving old article stays unread.
            conn.execute("UPDATE articles SET is_read = 0 WHERE id = 'old'")
            db._triage_baseline(conn)
            assert conn.execute(
                "SELECT is_read FROM articles WHERE id = 'old'"
            ).fetchone()[0] == 0
