"""Cover tcreddata/street_pages.py — street research from houses with no feed (Oaktree)."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone

import requests

from tcreddata import store as db
from tcreddata import street_pages as sp

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)
MEMO = "/insights/memo/a-layman-thinks-about-ai"
QUARTERLY = "/insights/insight-commentary/market-commentary/credit-quarterly-new-terms"
TEASER = "/insights/insight-commentary/market-commentary/2027-investment-outlook"
OLD = "/insights/memo/an-old-memo"


def _listing(items: list[tuple[str, str, str, str]]) -> str:
    data = [{"InsightId": "0", "Title": t, "IsoDate": d, "PosterImageSourceUrl": "https://x/y.png",
             "MoreLink": link, "CategoryText": cat} for t, d, link, cat in items]
    return f'<html><body><div data-model="{html.escape(json.dumps(data, separators=(",", ":")))}"></div></body></html>'


LISTING = _listing([
    ("2027 Investment Outlook", "2026-12-16T08:00:00.0000000Z", TEASER, "Market Commentary"),
    ("A Layman Thinks About AI", "2026-11-11T08:00:00.0000000Z", MEMO, "memos"),
    ("A Layman Thinks About AI (Audio)", "2026-11-11T08:00:00.0000000Z",
     "/insights/memo-podcast/a-layman-thinks-about-ai-(audio)", "memos"),
    ('Bloomberg: Oaktree on "credit" stress', "2026-10-06T08:00:00.0000000Z",
     "https://www.bloomberg.com/news/videos/x", "press"),
    ("Credit Quarterly: New terms", "2026-10-08T08:00:00.0000000Z", QUARTERLY, "Market Commentary"),
    ("An Old Memo", "2024-01-05T08:00:00.0000000Z", OLD, "memos"),
    ("A Layman Thinks About AI", "2026-11-11T08:00:00.0000000Z", MEMO, "memos"),  # listed twice
])


def _piece(paragraph: str, n: int = 30) -> str:
    body = "".join(f"<p>{paragraph} {i}.</p>" for i in range(n))
    return (f"<html><body><nav><p>Menu</p></nav><main><div class='article-content'><script>var a=1;</script>"
            f"<p><a href='/x.pdf'>PDF (English)</a></p><h2>Heading</h2><ul><li><p>A listed point</p></li></ul>{body}<p>© 2026 Oaktree Capital Management, L.P.</p></div></main>"
            f"<footer><p>Footer text</p></footer></body></html>")


class TestParsing:
    def test_listing_keeps_written_pieces_once_newest_first(self):
        items = sp.parse_oaktree_listing(LISTING)
        assert [i["url"] for i in items] == [sp.OAKTREE_BASE + p for p in (TEASER, MEMO, QUARTERLY, OLD)]
        assert items[1]["title"] == "A Layman Thinks About AI"
        assert items[1]["published_at"] == "2026-11-11T08:00:00+00:00"

    def test_body_is_the_article_only_and_keeps_the_notice(self):
        body = sp.parse_oaktree_body(_piece("Spreads are tight and terms are loose"))
        assert body.startswith("Heading\n\nA listed point\n\nSpreads are tight")
        assert body.count("A listed point") == 1 and "PDF (English)" not in body
        assert body.endswith("© 2026 Oaktree Capital Management, L.P.")
        assert "Menu" not in body and "Footer" not in body and "var a" not in body

    def test_teaser_page_has_no_body(self):
        assert sp.parse_oaktree_body("<html><main><p>Explore the full report</p></main></html>") is None


class TestFetch:
    def _wire(self, monkeypatch, pages: dict[str, str]) -> list[str]:
        fetched: list[str] = []

        def fake_get(url):
            fetched.append(url)
            if url not in pages:
                raise requests.ConnectionError(url)
            return pages[url]

        monkeypatch.setattr(sp, "_get", fake_get)
        monkeypatch.setattr(sp.time, "sleep", lambda s: None)
        return fetched

    def _articles(self):
        with db.get_conn() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT title, url, source_type, feed_name, published_at, content_text FROM articles ORDER BY published_at")]

    def test_stores_recent_pieces_once_and_skips_teasers_and_old_ones(self, fresh_db, monkeypatch):
        base = sp.OAKTREE_BASE
        pages = {sp.OAKTREE_LISTING: LISTING, base + MEMO: _piece("AI capex is debt financed"),
                 base + QUARTERLY: _piece("Covenants are weaker"),
                 base + TEASER: "<html><main><p>Explore the full report</p></main></html>"}
        fetched = self._wire(monkeypatch, pages)
        assert sp.fetch_oaktree(NOW) == 2
        rows = self._articles()
        assert [r["title"] for r in rows] == ["Credit Quarterly: New terms", "A Layman Thinks About AI"]
        assert all(r["source_type"] == "street" and r["feed_name"] == "Oaktree Capital" for r in rows)
        assert "AI capex is debt financed" in rows[1]["content_text"]
        assert base + OLD not in fetched  # older than the window: never requested
        # second run: only the listing is requested again
        fetched.clear()
        assert sp.fetch_oaktree(NOW) == 0
        assert fetched == [sp.OAKTREE_LISTING]

    def test_a_failed_page_is_retried_next_run(self, fresh_db, monkeypatch):
        base = sp.OAKTREE_BASE
        pages = {sp.OAKTREE_LISTING: _listing([("Memo", "2026-12-01T08:00:00.0000000Z", MEMO, "memos")])}
        self._wire(monkeypatch, pages)
        assert sp.fetch_oaktree(NOW) == 0
        pages[base + MEMO] = _piece("The site is back online and the memo reads in full")
        assert sp.fetch_oaktree(NOW) == 1

    def test_caps_pages_per_run(self, fresh_db, monkeypatch):
        items = [(f"Memo {i}", f"2026-12-{i + 1:02d}T08:00:00.0000000Z", f"/insights/memo/m{i}", "memos")
                 for i in range(9)]
        pages = {sp.OAKTREE_LISTING: _listing(items)}
        pages.update({f"{sp.OAKTREE_BASE}/insights/memo/m{i}": _piece(f"Body of memo number {i}, long enough to count") for i in range(9)})
        self._wire(monkeypatch, pages)
        assert sp.fetch_oaktree(NOW) == sp.MAX_PAGES_PER_RUN
        assert sp.fetch_oaktree(NOW) == 9 - sp.MAX_PAGES_PER_RUN


class TestTbac:
    INDEX = """<html><body><main>
      <a href="/news/press-releases/sb0675">Financing Estimates: 2026 - 4th Quarter</a>
      <a href="/news/press-releases/sb0679">TBAC Report to Secretary: 2026 - 4th Quarter</a>
      <a href="/news/press-releases/sb0680">TBAC Minutes: 2026 - 4th Quarter​</a>
      <a href="/system/files/221/TBACCharge1Q42026.pdf">TBAC Presentation to Treasury: (Charge 1</a>
      <a href="/news/press-releases/sb0679">TBAC Report to Secretary: 2026 - 4th Quarter</a>
    </main></body></html>"""

    @staticmethod
    def _release(text):
        body = "".join(f"<p>{text} {i}.</p>" for i in range(30))
        return (f"<html><body><time datetime='2026-11-04T13:30:00Z'>November 4, 2026</time>"
                f"<div class='field--name-field-news-body'>{body}</div><footer><p>Footer</p></footer></body></html>")

    def test_index_keeps_the_report_and_minutes_only(self):
        items = sp.parse_tbac_index(self.INDEX)
        assert [(i["title"], i["url"]) for i in items] == [
            ("TBAC Report to Secretary: 2026 - 4th Quarter", sp.TBAC_BASE + "/news/press-releases/sb0679"),
            ("TBAC Minutes: 2026 - 4th Quarter", sp.TBAC_BASE + "/news/press-releases/sb0680")]

    def test_stores_each_document_once_with_its_release_time(self, fresh_db, monkeypatch):
        pages = {sp.TBAC_INDEX: self.INDEX,
                 sp.TBAC_BASE + "/news/press-releases/sb0679": self._release("Dealers expect coupon sizes to rise"),
                 sp.TBAC_BASE + "/news/press-releases/sb0680": self._release("The Committee discussed bill supply")}
        fetched = []

        def fake_get(url):
            fetched.append(url)
            return pages[url]

        monkeypatch.setattr(sp, "_get", fake_get)
        monkeypatch.setattr(sp.time, "sleep", lambda s: None)
        assert sp.fetch_tbac(NOW) == 2
        with db.get_conn() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT title, feed_name, source_type, published_at, content_text FROM articles ORDER BY title")]
        assert [r["title"] for r in rows] == ["TBAC Minutes: 2026 - 4th Quarter", "TBAC Report to Secretary: 2026 - 4th Quarter"]
        assert all(r["source_type"] == "street" and r["published_at"] == "2026-11-04T13:30:00+00:00" for r in rows)
        assert "Footer" not in rows[1]["content_text"] and "coupon sizes" in rows[1]["content_text"]
        fetched.clear()
        assert sp.fetch_tbac(NOW) == 0 and fetched == [sp.TBAC_INDEX]
