"""Cover tcreddata/private_credit.py — the Proskauer Private Credit Default Index."""

from __future__ import annotations

import pytest

from tcreddata import private_credit as pc
from tcreddata import store as db

BASE = "https://www.proskauer.com"
NEW = BASE + "/report/proskauers-private-credit-default-index-reveals-rate-of-241-for-q3-2026"
TWIN = BASE + "/release/proskauers-private-credit-default-index-reveals-rate-of-241-for-q3-2026-pr"
OLD = BASE + "/report/proskauer-q3-private-credit-default-index-decreases-to-195"
PLAIN = BASE + "/report/proskauer-releases-2022-q1-private-credit-default-index"


def _page(body: str) -> str:
    return f"<html><head><script>var x='9.99%';</script></head><body><nav>1.11%</nav><p>{body}</p></body></html>"


NEW_HTML = _page("NEW YORK, October 27, 2026 – Proskauer today released its latest Private Credit Default "
                 "Index. The Index revealed a default rate of 2.41% for the period of July 1, 2026 – "
                 "September 30, 2026. The rate represents a decrease from 2.51% in Q2 2026.")
# headline number is not the first percentage on the page, and no period is given
OLD_HTML = _page("NEW YORK, October 24, 2024 – The overall default rate of 2.71% last quarter fell: "
                 "the Index reports a default rate of 1.95% for the third quarter.")
PLAIN_HTML = _page("New York, May 19, 2022 - Proskauer's index showed an overall default rate of 1.12%.")


def _series():
    with db.get_conn() as conn:
        return [(r["date"], r["value"]) for r in conn.execute(
            "SELECT date, value FROM metrics WHERE series_id = ? ORDER BY date", (pc.PCDI_SERIES,))]


class TestParse:
    def test_stated_period_and_address_rate(self):
        assert pc.parse_pcdi(NEW, NEW_HTML) == ("2026-07-01", 2.41)

    def test_address_rate_beats_first_percentage_and_quarter_comes_from_release_date(self):
        assert pc.parse_pcdi(OLD, OLD_HTML) == ("2024-07-01", 1.95)

    def test_plain_address_uses_the_stated_default_rate(self):
        assert pc.parse_pcdi(PLAIN, PLAIN_HTML) == ("2022-01-01", 1.12)

    def test_january_release_reports_the_prior_years_fourth_quarter(self):
        html = _page("NEW YORK, January 26, 2026 – the default rate was 2.46%.")
        assert pc.parse_pcdi(PLAIN, html) == ("2025-10-01", 2.46)

    def test_no_quarter_or_no_rate_is_rejected(self):
        assert pc.parse_pcdi(PLAIN, _page("The default rate was 5.9%.")) is None
        assert pc.parse_pcdi(PLAIN, _page("NEW YORK, May 3, 2021 – a new index.")) is None

    def test_quoted_priors_stop_before_the_borrower_size_bands(self):
        html = _page("The Index revealed a default rate of 1.64%, down from 2.15% in Q1 2023. Companies "
                     "with EBITDA greater than $50mm had 0.8%, a decrease from 2.6% in Q4 2022.")
        assert pc.parse_pcdi_priors(html) == {"2023-01-01": 2.15}

    def test_sitemap_filter(self):
        xml = (f"<loc>{NEW}</loc><loc>{BASE}/uploads/private-credit-default-index-q3-2026</loc>"
               f"<loc>{BASE}/report/something-else</loc><loc>{TWIN}</loc>")
        assert pc.pcdi_pages([xml]) == [TWIN, NEW]


class TestFetch:
    def _wire(self, monkeypatch, pages: dict[str, str]):
        fetched: list[str] = []

        def fake_get(url):
            fetched.append(url)
            if url == pc.SITEMAP_INDEX:
                return f"<loc>{BASE}/sitemap_0.xml</loc>"
            if url.endswith("sitemap_0.xml"):
                return "".join(f"<loc>{u}</loc>" for u in pages)
            return pages[url]

        monkeypatch.setattr(pc, "_get", fake_get)
        return fetched

    def test_stores_each_quarter_once_and_fills_quoted_gaps(self, fresh_db, monkeypatch):
        fetched = self._wire(monkeypatch, {NEW: NEW_HTML, TWIN: NEW_HTML, OLD: OLD_HTML})
        assert pc.fetch_pcdi() == 3
        # Q2 2026 has no page of its own: taken from the Q3 release's comparison
        assert _series() == [("2024-07-01", 1.95), ("2026-04-01", 2.51), ("2026-07-01", 2.41)]
        fetched.clear()
        assert pc.fetch_pcdi() == 0                      # nothing new: no release is re-read
        assert all("sitemap" in u for u in fetched)

    def test_quoted_figure_never_overwrites_a_release(self, fresh_db, monkeypatch):
        q2 = BASE + "/report/proskauers-private-credit-default-index-reveals-rate-of-250-for-q2-2026"
        q2_html = _page("NEW YORK, July 28, 2026 – a default rate of 2.50% for the period of "
                        "April 1, 2026 – June 30, 2026.")
        self._wire(monkeypatch, {NEW: NEW_HTML, q2: q2_html})
        pc.fetch_pcdi()
        assert dict(_series())["2026-04-01"] == 2.5

    def test_empty_sitemap_raises(self, fresh_db, monkeypatch):
        self._wire(monkeypatch, {})
        with pytest.raises(RuntimeError):
            pc.fetch_pcdi()
