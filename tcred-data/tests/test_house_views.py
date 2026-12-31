"""Cover tcreddata/house_views.py — structured views from street research."""

from __future__ import annotations

import json

from tcreddata import house_views as hv
from tcreddata import store as db

BODY = "Our rates strategists expect the Fed to hold through mid-2027. " * 30
GOOD = json.dumps({
    "is_view": True, "house": "Morgan Stanley", "speaker": "A. Strategist", "topics": ["Rates", "fed"],
    "call": "The Fed holds at 4.25% through mid-2027.", "stance": "Bearish", "horizon": "2027",
    "forecasts": [{"what": "10-year Treasury yield", "value": "4.5%", "by": "end-2027"},
                  {"what": "no value given"}, "junk"],
    "reasoning": "Inflation is sticky.", "risks": "A labour-market break.", "versus_consensus": "ABOVE",
    "extra": "dropped"})


def _put(id_, source_type="street", body=BODY, score=4, title="Rates in 2027", day="2026-12-20"):
    db.upsert_article({"id": id_, "feed_name": "Morgan Stanley: Thoughts on the Market", "feed_category": "macro",
                       "title": title, "snippet": "s", "url": f"https://example.com/{id_}",
                       "published_at": f"{day}T00:00:00+00:00", "fetched_at": f"{day}T00:00:00+00:00",
                       "source_type": source_type, "content_text": body})
    if score is not None:
        db.update_article_relevance(id_, score, "[]")


def _views():
    with db.get_conn() as conn:
        return {r["id"]: json.loads(r["house_view"]) for r in
                conn.execute("SELECT id, house_view FROM articles WHERE house_view IS NOT NULL")}


class TestParse:
    def test_cleans_and_bounds_a_good_reply(self):
        v = hv.parse_view("```json\n" + GOOD + "\n```")
        assert v["stance"] == "bearish" and v["versus_consensus"] == "above"
        assert v["topics"] == ["rates", "fed"]
        assert v["forecasts"] == [{"what": "10-year Treasury yield", "value": "4.5%", "by": "end-2027"}]
        assert "extra" not in v

    def test_not_a_view(self):
        assert hv.parse_view('Here you go: {"is_view": false, "call": "ignored"}') == {"is_view": False}

    def test_rejects_anything_else(self):
        for raw in ("", "I cannot help with that.", "[1, 2]", '{"call": "no flag"}',
                    '{"is_view": true, "call": ""}', '{"is_view": "yes", "call": "x"}'):
            assert hv.parse_view(raw) is None

    def test_unknown_labels_fall_back(self):
        v = hv.parse_view(json.dumps({"is_view": True, "call": "Spreads widen.", "stance": "sell everything",
                                      "versus_consensus": "who knows", "forecasts": None, "topics": None}))
        assert v["stance"] == "mixed" and v["versus_consensus"] == "not stated" and v["forecasts"] == []


class TestExtract:
    def test_reads_only_scored_street_pieces_with_a_body(self, fresh_db):
        _put("a")
        _put("news", source_type="news")
        _put("thin", body="short")
        _put("low", score=2)
        _put("unscored", score=None)
        prompts = []

        def run(prompt):
            prompts.append(prompt)
            return GOOD

        assert hv.extract_house_views(run=run) == 1
        assert list(_views()) == ["a"]
        assert "<piece>" in prompts[0] and "Title: Rates in 2027" in prompts[0]
        assert hv.extract_house_views(run=run) == 0 and len(prompts) == 1  # not read twice

    def test_bad_reply_stays_pending_and_non_view_is_recorded(self, fresh_db):
        _put("promo", title="Join our webinar", day="2026-12-21")
        _put("real", day="2026-12-20")
        replies = iter(['{"is_view": false}', "sorry"])
        assert hv.extract_house_views(run=lambda p: next(replies)) == 1
        assert _views() == {"promo": {"is_view": False}}
        assert [a["id"] for a in hv.pending(10)] == ["real"]

    def test_stops_after_repeated_failures_and_respects_the_cap(self, fresh_db):
        for i in range(5):
            _put(f"a{i}", day=f"2026-12-{10 + i}")
        calls = []

        def broken(prompt):
            calls.append(1)
            raise RuntimeError("not signed in")

        assert hv.extract_house_views(run=broken) == 0 and len(calls) == 2
        assert hv.extract_house_views(limit=3, run=lambda p: GOOD) == 3

    def test_no_command_line_program_means_no_work(self, fresh_db, monkeypatch):
        _put("a")
        monkeypatch.setattr(hv, "_claude_bin", lambda: None)
        assert hv.extract_house_views() == 0 and _views() == {}

    def test_body_is_capped_in_the_prompt(self):
        p = hv.build_prompt({"feed_name": "f", "title": "t", "published_at": None, "content_text": "x" * 99999})
        assert len(p) < hv.MAX_BODY_CHARS + 200
