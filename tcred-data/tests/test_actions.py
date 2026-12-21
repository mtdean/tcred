"""tcreddata/actions.py through the control API: each refresh action returns the JSON the dashboard's
refresh route used to build in-process, and stamps its last-refresh meta key."""
from __future__ import annotations

import pytest  # noqa: F401

from tcreddata import store as db

# ─── POST refresh routes — wiring only (data fns are mocked) ─────────────────
class TestRefreshRouteWiring:
    def test_indicators_refresh_returns_row_count(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr(
            "tcreddata.indicators.compute_all_indicators", lambda: 42
        )
        resp = service_client.post("/actions/indicators_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"rows": 42}

    def test_hhdc_refresh_returns_row_count(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr(
            "tcreddata.hhdc.fetch_hhdc_transitions", lambda: 7
        )
        resp = service_client.post("/actions/hhdc_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"rows": 7}

    def test_edgar_refresh_returns_inserted_count(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr(
            "tcreddata.edgar.fetch_abs_filings", lambda days_back=3: 12
        )
        resp = service_client.post("/actions/edgar_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"inserted": 12}

    def test_market_refresh_returns_row_count_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr("tcreddata.market.fetch_market_data", lambda: 9000)
        resp = service_client.post("/actions/market_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"rows": 9000}
        assert db.get_meta("last_market_refresh") is not None

    def test_fred_refresh_returns_both_counts_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr("tcreddata.fred.fetch_fred_series", lambda: 1500)
        monkeypatch.setattr(
            "tcreddata.indicators.compute_all_indicators", lambda: 300
        )
        resp = service_client.post("/actions/fred_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"fred_rows": 1500, "indicator_rows": 300}
        assert db.get_meta("last_fred_refresh") is not None

    def test_bdc_refresh_sets_meta_marker(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr("tcreddata.bdc.fetch_bdc_data", lambda: 5)
        resp = service_client.post("/actions/bdc_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"holdings_stored": 5}
        assert db.get_meta("last_bdc_refresh") is not None

# ─── POST /api/articles/refresh — fetch + classify loop wiring ───────────────
class TestArticlesRefreshRoute:
    def test_classify_loop_accumulates_until_zero_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        async def fake_fetch():
            return 17

        batches = iter([5, 3, 0])

        async def fake_classify(batch_size=50):
            return next(batches)

        summary_batches = iter([2, 0])

        async def fake_summarize(batch_size=8, min_score=4):
            return next(summary_batches)

        monkeypatch.setattr("tcreddata.feeds.fetch_all_feeds", fake_fetch)
        monkeypatch.setattr("tcreddata.classifier.classify_articles", fake_classify)
        monkeypatch.setattr("tcreddata.summarizer.summarize_articles", fake_summarize)
        # Never reach a real mailbox from a test (the shared key file supplies Gmail credentials).
        monkeypatch.setattr("tcreddata.gmail_ingest.fetch_meco_newsletters", lambda *a, **k: 0)

        resp = service_client.post("/actions/articles_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"fetched": 17, "classified": 8, "summarized": 2}
        assert db.get_meta("last_news_refresh") is not None

    def test_summarize_endpoint_loops_until_zero(
        self, service_client, fresh_db, monkeypatch
    ):
        batches = iter([8, 3, 0])

        async def fake_summarize(batch_size=8, min_score=4):
            return next(batches)

        monkeypatch.setattr("tcreddata.summarizer.summarize_articles", fake_summarize)

        resp = service_client.post("/actions/summarize")
        assert resp.status_code == 200
        assert resp.json() == {"summarized": 11}

# ─── More POST refresh wiring (424B5 / regulatory / KBRA) ────────────────────
class TestMoreRefreshRouteWiring:
    def test_abs_new_issues_refresh_passes_days_back_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        seen = {}

        def fake_fetch(days_back=14):
            seen["days_back"] = days_back
            return 11

        monkeypatch.setattr(
            "tcreddata.abs_parser.fetch_and_parse_abs_424b5", fake_fetch
        )
        resp = service_client.post("/actions/abs_new_issues_refresh", json={"days_back": 30})
        assert resp.status_code == 200
        assert resp.json() == {"tranches_stored": 11}
        assert seen["days_back"] == 30
        assert db.get_meta("last_abs_424b5_refresh") is not None

    def test_regulatory_refresh_returns_count_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr(
            "tcreddata.regulatory.fetch_regulatory_actions",
            lambda days_back=7: 4,
        )
        resp = service_client.post("/actions/regulatory_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"actions_stored": 4}
        assert db.get_meta("last_regulatory_refresh") is not None

    def test_regulatory_score_returns_count_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr(
            "tcreddata.regulatory.score_regulatory_actions",
            lambda limit=100: 6,
        )
        resp = service_client.post("/actions/regulatory_score")
        assert resp.status_code == 200
        assert resp.json() == {"actions_scored": 6}
        assert db.get_meta("last_regulatory_score") is not None

    def test_kbra_refresh_returns_count_and_sets_meta(
        self, service_client, fresh_db, monkeypatch
    ):
        monkeypatch.setattr("tcreddata.kbra.process_kbra_presales", lambda: 2)
        resp = service_client.post("/actions/kbra_refresh")
        assert resp.status_code == 200
        assert resp.json() == {"presales_processed": 2}
        assert db.get_meta("last_kbra_refresh") is not None
