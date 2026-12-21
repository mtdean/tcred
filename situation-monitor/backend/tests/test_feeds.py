"""Cover data/feeds.py — RSS/Atom fetcher, health checker, source slugging.

Strategy:
  * Pure helpers (_hash_url, derive_source_type, strip_html) get table-driven tests.
  * Async fetch paths run against `mocked_aiohttp` so no real network calls fire.
  * Persistence is verified by querying the test DB after fetch_all_feeds().
  * Failure paths (HTTP 500, missing URL, network exception) must return 0 cleanly.
"""

from __future__ import annotations

import pytest


from data import feeds as f

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Sample Feed</title>
    <link>https://example.com</link>
    <description>desc</description>
    <item>
      <title>Headline One</title>
      <link>https://example.com/one</link>
      <description><![CDATA[<p>Some &amp; <b>HTML</b> snippet</p>]]></description>
      <pubDate>Wed, 28 May 2026 12:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Headline Two</title>
      <link>https://example.com/two</link>
      <description>Plain text snippet</description>
      <pubDate>Thu, 29 May 2026 09:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

class TestPublisherTier:
    @pytest.fixture(autouse=True)
    def tiers(self, monkeypatch):
        monkeypatch.setattr(f, "load_data_sources", lambda: {
            "publisher_tiers": {
                "trusted": ["WSJ", "GlobalCapital"],
                "junk": ["PR Newswire", "Stock Titan"],
            }
        })

    @pytest.mark.parametrize("pub, tier", [
        ("WSJ", "trusted"),
        ("The WSJ Online", "trusted"),          # substring match
        ("globalcapital", "trusted"),           # case-insensitive
        ("Stock Titan", "junk"),
        ("Newswatch via PR Newswire", "junk"),
        ("Random Blog", "unknown"),
        (None, "unknown"),
    ])
    def test_mapping(self, pub, tier):
        assert f.publisher_tier(pub) == tier

    def test_junk_wins_over_trusted(self):
        # A junk wire syndicating under a trusted banner stays junk.
        assert f.publisher_tier("WSJ via PR Newswire") == "junk"

    def test_rank_ordering(self):
        assert f.publisher_tier_rank("WSJ") < f.publisher_tier_rank("Blog")
        assert f.publisher_tier_rank("Blog") < f.publisher_tier_rank("Stock Titan")

# ─── extract_full_text ───────────────────────────────────────────────────────
def _rss_with_content(body_html: str) -> str:
    """One-item RSS feed carrying a <content:encoded> full body."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>Full Content Feed</title>
    <link>https://example.com</link>
    <item>
      <title>Long Read</title>
      <link>https://example.com/long</link>
      <description>Short teaser only</description>
      <content:encoded><![CDATA[{body_html}]]></content:encoded>
      <pubDate>Wed, 28 May 2026 12:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""
