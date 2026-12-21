"""Tests for the analyst desk layer — data/desks.py and data/desk_engine.py."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from cache import db
from data import desk_engine as de
from data import desks as dk
from tests.seed import store_series
from tests import seed


def _months_back(n: int) -> list[str]:
    t = date.today().replace(day=1)
    out = []
    for _ in range(n):
        out.append(t.isoformat())
        t = (t - timedelta(days=1)).replace(day=1)
    return out[::-1]


def _seed(series_id: str, category: str, values: list[float]) -> list[str]:
    dates = _months_back(len(values))
    store_series(series_id, series_id, list(zip(dates, values)), category=category)
    return dates


def _article(id_, title, summary="", score=5, hours_ago=2):
    ts = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    seed.upsert_article({"id": id_, "feed_name": "Feed", "feed_category": "macro", "title": title,
                       "snippet": summary, "url": f"https://x/{id_}", "published_at": ts,
                       "fetched_at": ts})
    seed.update_article_relevance(id_, score, "[]")


# ─── Catalog & routing ──────────────────────────────────────────────────────
def test_catalog_is_consistent():
    ids = [d.id for d in dk.DESKS]
    assert len(ids) == len(set(ids)) == 7
    from data.analyst_tools import TOOL_DISPATCH
    for d in dk.DESKS:
        assert set(d.tools) <= set(TOOL_DISPATCH), d.id
        assert set(d.blocks) <= set(dk.BLOCKS), d.id


def test_route_articles_by_topic_with_news_policy_fallback(fresh_db):
    _article("a1", "Fed signals rate cut as CPI cools")
    _article("a2", "Subprime auto ABS spreads widen on new deal")
    _article("a3", "Something about a celebrity")            # no desk claims it
    _article("a4", "CFPB finalises rule on overdraft fees")
    _article("old", "Fed holds", hours_ago=200)
    routed = dk.route_articles(hours=48)
    titles = {k: [a["title"] for a in v] for k, v in routed.items()}
    assert "Fed signals rate cut as CPI cools" in titles["us_macro"]
    assert "Subprime auto ABS spreads widen on new deal" in titles["sf_abf"]
    assert "Subprime auto ABS spreads widen on new deal" in titles["consumer"]
    assert "Something about a celebrity" in titles["news_policy"]
    assert "CFPB finalises rule on overdraft fees" in titles["news_policy"]
    assert not any("Fed holds" == t for v in titles.values() for t in v)


# ─── Context ────────────────────────────────────────────────────────────────
def test_series_brief_changes_and_percentile(fresh_db):
    _seed("BAMLH0A0HYM2", "spreads", [3.0 + i * 0.05 for i in range(40)])
    b = dk.series_brief("BAMLH0A0HYM2")
    assert b["value"] == 4.95
    assert b["chg_1m"] == pytest.approx(0.05)
    assert b["chg_1y"] == pytest.approx(0.6)
    assert b["pctl_5y"] > 90


def test_period_context_lists_desk_series_and_blocks(fresh_db):
    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2, 3.4])
    _seed("UNRATE", "macro", [4.0, 4.1, 4.2])
    ctx = dk.build_context(dk.DESK_BY_ID["credit"], "period", routed_news={"credit": []})
    ids = [s["id"] for s in ctx["series"]]
    assert "BAMLH0A0HYM2" in ids and "UNRATE" not in ids
    assert "leveraged_scorecard" in ctx           # domain block ran
    assert not dk.is_quiet(ctx)


def test_daily_context_only_new_prints_and_quiet_detection(fresh_db):
    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2, 3.4])
    ctx = dk.build_context(dk.DESK_BY_ID["credit"], "daily", routed_news={}, movers={"metrics": [], "events": []})
    assert ctx["new_prints"] == [] and "series" not in ctx
    assert dk.is_quiet(ctx)
    with db.get_conn() as conn:
        conn.execute("INSERT INTO metric_prints (series_id, date, first_seen_at) VALUES (?, ?, ?)",
                     ("BAMLH0A0HYM2", date.today().isoformat(), datetime.now(timezone.utc).isoformat()))
    ctx = dk.build_context(dk.DESK_BY_ID["credit"], "daily", routed_news={}, movers={"metrics": [], "events": []})
    assert [p["id"] for p in ctx["new_prints"]] == ["BAMLH0A0HYM2"]
    assert not dk.is_quiet(ctx)


def test_compact_drops_histories_and_caps_lists():
    out = dk.compact({"latest": 1.23456, "history": [1, 2], "rows": list(range(50))}, max_list=5)
    assert out == {"latest": 1.2346, "rows": [45, 46, 47, 48, 49]}


# ─── Evidence verification ──────────────────────────────────────────────────
def test_verify_memo_classifies_evidence(fresh_db):
    dates = _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.1, 3.2, 3.3])
    memo = {"key_points": [{"point": "HY wider", "importance": "high", "evidence": [
        {"series_id": "BAMLH0A0HYM2", "kind": "level", "value": 3.3, "date": dates[-1], "note": ""},
        {"series_id": "BAMLH0A0HYM2", "kind": "change_1m", "value": 0.1, "date": dates[-1], "note": ""},
        {"series_id": "BAMLH0A0HYM2", "kind": "level", "value": 4.5, "date": dates[-1], "note": ""},
        {"series_id": "NOPE", "kind": "level", "value": 1.0, "date": "", "note": ""},
        {"series_id": "", "kind": "other", "value": None, "date": "", "note": "news"},
    ]}]}
    checks = de.verify_memo(memo)
    assert checks["verified"] == 2
    assert checks["mismatch"] == 1 and checks["issues"][0]["actual"] == 3.3
    assert checks["unknown_series"] == 1
    assert checks["unverifiable"] == 1


# ─── Engine with a stubbed Claude client ────────────────────────────────────
def _memo(desk_id: str) -> dict:
    return {"headline": f"{desk_id} call", "stance": "stable", "conviction": "medium",
            "summary": "s", "key_points": [{"point": "p", "importance": "high", "evidence": []}],
            "watch_items": [{"title": "w", "severity": "watch", "why": "y"}],
            "questions_for_other_desks": []}


EVALUATION = {"headline": "Late-cycle drift", "regime_read": "r",
              "narrative_md": "Credit is drifting wider while the consumer holds.",
              "watch_items": [{"title": "HY", "severity": "warn", "why": "w", "desks": ["credit"],
                               "status": "new"},
                              {"title": "Card", "severity": "warn", "why": "c", "desks": ["consumer"],
                               "status": "continuing"}],
              "conflicts": [], "desk_grades": [{"desk": "credit", "grade": "strong", "note": "n"}]}


@pytest.fixture
def stub_claude(monkeypatch):
    calls = {"stream": [], "create": []}

    def _msg(text):
        m = MagicMock()
        m.content = [MagicMock(type="text", text=text)]
        m.stop_reason = "end_turn"
        m.usage = MagicMock(input_tokens=100, output_tokens=50)
        return m

    class _Stream:
        def __init__(self, kw):
            self.kw = kw

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            system = self.kw["system"]
            if "chief strategist" in system:
                return _msg(json.dumps(EVALUATION))
            desk_id = next(d.id for d in dk.DESKS if f"the {d.name} desk" in system)
            return _msg(json.dumps(_memo(desk_id)))

    class _BetaMessages:
        def stream(self, **kw):
            calls["stream"].append(kw)
            return _Stream(kw)

        def create(self, **kw):
            calls["create"].append(kw)
            return _msg("Credit desk: HY OAS at the 96th percentile.")

    class _Client:
        def __init__(self, *a, **k):
            self.beta = MagicMock(messages=_BetaMessages())
            self.messages = self.beta.messages

    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _Client)
    monkeypatch.setattr(de.settings, "ANTHROPIC_API_KEY", "test-key")
    return calls


def test_run_desk_layer_period_persists_memos_and_evaluation(fresh_db, stub_claude):
    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2])
    run = de.run_desk_layer("briefing", "period")
    assert run["evaluation"]["headline"] == "Late-cycle drift"
    assert {m["desk_id"] for m in run["memos"]} == {d.id for d in dk.DESKS}
    assert all(m["status"] == "ok" for m in run["memos"])
    # every call is Opus 5.5 with a refusal fallback and a JSON schema
    kw = stub_claude["stream"][0]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert db.get_latest_desk_run("briefing")["id"] == run["id"]


def test_daily_run_skips_quiet_desks(fresh_db, stub_claude):
    _article("a1", "Fed signals rate cut as CPI cools")
    _article("a2", "Fed officials see more cuts ahead")
    run = de.run_desk_layer("digest", "daily")
    status = {m["desk_id"]: m["status"] for m in run["memos"]}
    assert status["us_macro"] == "ok"
    assert status["consumer"] == "quiet"
    # 1 desk + evaluator only — quiet desks cost nothing
    assert len(stub_claude["stream"]) == sum(s == "ok" for s in status.values()) + 1


def test_all_quiet_raises(fresh_db, stub_claude):
    with pytest.raises(de.DeskError):
        de.run_desk_layer("digest", "daily")


def test_desk_error_is_isolated(fresh_db, stub_claude, monkeypatch):
    real = de._structured_call

    def flaky(client, system, user, schema, effort):
        if "the Credit desk" in system:
            raise de.DeskError("boom")
        return real(client, system, user, schema, effort)

    monkeypatch.setattr(de, "_structured_call", flaky)
    run = de.run_desk_layer("briefing", "period")
    status = {m["desk_id"]: m["status"] for m in run["memos"]}
    assert status["credit"] == "error" and status["us_macro"] == "ok"
    assert run["evaluation"]["narrative_md"]


def test_desk_digest_and_briefing_surfaces(fresh_db, stub_claude):
    from data import analyst
    from data.digest import generate_desk_digest

    _article("a1", "Fed signals rate cut as CPI cools")
    _article("a2", "Fed officials see more cuts ahead")
    d = generate_desk_digest()
    assert d["summary"].startswith("Credit is drifting") and d["desk_run_id"].startswith("drn_")
    assert d["model"] == "desks:claude-opus-5-5"

    b = analyst.generate_briefing(period_label="2026-12")
    assert b["desk_run_id"].startswith("drn_")
    snap = json.loads(b["snapshot_json"])
    assert snap["kind"] == "desk_run" and len(snap["memos"]) == 7
    assert json.loads(b["watch_items"])[0]["desks"] == ["credit"]


def test_ask_desk_and_chat_dispatch(fresh_db, stub_claude):
    from data import analyst

    out = de.ask_desk("credit", "Where are HY spreads?")
    assert out["answer"].startswith("Credit desk")
    kw = stub_claude["create"][-1]
    assert {t["name"] for t in kw["tools"]} == set(dk.DESK_BY_ID["credit"].tools)
    # the chat's tool dispatcher routes ask_desk to the desk
    res = json.loads(analyst._dispatch_tool("ask_desk", {"desk": "credit", "question": "q"}))
    assert res["desk"] == "credit" and "96th" in res["answer"]


def test_desk_routes(api_client, fresh_db, stub_claude):
    assert api_client.get("/api/desks/latest?surface=digest").status_code == 404
    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2])
    run = de.run_desk_layer("briefing", "period")
    body = api_client.get("/api/desks/latest?surface=briefing").json()
    assert body["id"] == run["id"] and body["memos"][0]["name"]
    assert api_client.get(f"/api/desks/runs/{run['id']}").status_code == 200
    assert len(api_client.get("/api/desks").json()["desks"]) == 7


def test_verify_accepts_lookback_variants_and_long_percentiles(fresh_db):
    # daily series: a "3m change" quoted from a 91-day source still verifies
    start = date.today() - timedelta(days=200)
    pts = [((start + timedelta(days=i)).isoformat(), 3.0 + i * 0.01) for i in range(200)]
    store_series("BAMLHE00EHYIOAS", "Euro HY", pts, category="global")
    last = pts[-1][0]
    v91 = round(pts[-1][1] - pts[-92][1], 4)
    memo = {"key_points": [{"point": "p", "importance": "high", "evidence": [
        {"series_id": "BAMLHE00EHYIOAS", "kind": "change_3m", "value": v91, "date": last, "note": ""},
    ]}]}
    assert de.verify_memo(memo)["verified"] == 1
    # since-1990 percentile: the max of a rising series is ~100
    _seed("GL_FR_NPL_NFC", "global", [1.0 + i for i in range(30)])
    memo = {"key_points": [{"point": "p", "importance": "high", "evidence": [
        {"series_id": "GL_FR_NPL_NFC", "kind": "percentile_since_1990", "value": 98.3, "date": "", "note": ""},
    ]}]}
    assert de.verify_memo(memo)["verified"] == 1


def test_prior_watch_items_feed_the_evaluator(fresh_db, stub_claude):
    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2])
    first = de.run_desk_layer("briefing", "period")
    assert de.prior_watch_items()[0]["title"] == "HY"
    de.run_desk_layer("briefing", "period")
    eval_call = [kw for kw in stub_claude["stream"] if "chief strategist" in kw["system"]][-1]
    assert "Previous watch lists" in eval_call["messages"][0]["content"]
    assert '"HY"' in eval_call["messages"][0]["content"]
    assert [w["title"] for w in de.new_warnings(first)] == ["HY"]   # continuing items excluded


def test_weekly_briefing_pushes_only_new_warnings(fresh_db, stub_claude, monkeypatch):
    from data import alerts, daily_brief

    _seed("BAMLH0A0HYM2", "spreads", [3.0, 3.2])
    sent = []
    monkeypatch.setattr(alerts, "deliver_event_alert",
                        lambda rule_id, body, title=None: sent.append((rule_id, title, body)) or True)
    from data import briefing_email
    emailed = []
    monkeypatch.setattr(briefing_email, "send_briefing_email",
                        lambda bid, force=False: emailed.append(bid) or {"sent": True, "reason": "ok"})
    assert daily_brief.run_weekly_briefing() == 1
    assert len(emailed) == 1
    assert len(sent) == 1
    rule_id, title, body = sent[0]
    assert rule_id == "desk_new_warning" and title == "TCRED Weekly · 1 new warning"
    assert "⚠ NEW: HY" in body and "Card" not in body
    b = db.get_latest_briefing()
    assert "-W" in b["period_label"] and b["desk_run_id"]

    # no new warnings → no push
    sent.clear()
    monkeypatch.setattr(de, "new_warnings", lambda run: [])
    daily_brief.run_weekly_briefing()
    assert sent == []


def test_morning_brief_leads_with_new_warnings(fresh_db, stub_claude, monkeypatch):
    from data import alerts, daily_brief

    _article("a1", "Fed signals rate cut as CPI cools")
    _article("a2", "Fed officials see more cuts ahead")
    pushes = []
    monkeypatch.setattr(alerts, "send_push",
                        lambda title, body, priority="default": pushes.append((title, body, priority)) or True)
    monkeypatch.setattr(daily_brief, "load_data_sources",
                        lambda: {"daily_brief": {"push": True, "watchlist_hits": False}})
    daily_brief.run_morning_brief()
    title, body, priority = pushes[0]
    assert body.startswith("⚠ NEW: HY") and priority == "high"
