"""Cover data/edgar.py — SEC EDGAR full-text search + classification helpers.

Strategy:
  * `_classify_asset_class` and `_classify_issuance_type` are pure regex tables —
    parametrize the documented buckets.
  * `edgar_index_url` builds a canonical URL from EFTS bits.
  * `_search_filings` and `fetch_abs_filings` hit EFTS; mock with `responses`.
  * `get_recent_filings` and `get_edgar_facets` are DB queries — seed and verify.
"""

from __future__ import annotations



from data import edgar as e
from tests import seed

NOW = "2026-05-29T12:00:00+00:00"

def _filing(accession_no="acc-1", **overrides):
    base = {
        "accession_no": accession_no,
        "company_name": "Honda Auto Receivables 2026-1",
        "form_type": "424B5",
        "filed_at": "2026-05-28",
        "description": "Pricing supplement",
        "url": "https://sec.gov/x",
        "asset_class": "auto loan",
        "issuance_type": "debt",
        "fetched_at": NOW,
    }
    base.update(overrides)
    return base

# ─── get_recent_filings ──────────────────────────────────────────────────────
class TestGetRecentFilings:
    def _seed(self):
        seed.upsert_edgar_filing(_filing(
            accession_no="a", company_name="Honda Auto Receivables",
            form_type="424B5", asset_class="auto loan",
            issuance_type="debt", filed_at="2026-05-28",
        ))
        seed.upsert_edgar_filing(_filing(
            accession_no="b", company_name="Chase Card",
            form_type="ABS-EE", asset_class="credit card",
            issuance_type="debt", filed_at="2026-05-29",
        ))
        seed.upsert_edgar_filing(_filing(
            accession_no="c", company_name="Boeing Co",
            form_type="S-3", asset_class="esoteric",
            issuance_type="equity", filed_at="2026-05-27",
        ))

    def test_orders_by_filed_at_desc(self, fresh_db):
        self._seed()
        rows = e.get_recent_filings(limit=10)
        assert [r["accession_no"] for r in rows] == ["b", "a", "c"]

    def test_form_type_filter(self, fresh_db):
        self._seed()
        rows = e.get_recent_filings(form_type="424B5")
        assert [r["accession_no"] for r in rows] == ["a"]

    def test_asset_class_filter(self, fresh_db):
        self._seed()
        rows = e.get_recent_filings(asset_class="credit card")
        assert [r["accession_no"] for r in rows] == ["b"]

    def test_issuance_type_filter(self, fresh_db):
        self._seed()
        rows = e.get_recent_filings(issuance_type="equity")
        assert [r["accession_no"] for r in rows] == ["c"]

    def test_limit_and_offset(self, fresh_db):
        self._seed()
        # limit=1 + offset=1 → second-newest, which is 'a'.
        rows = e.get_recent_filings(limit=1, offset=1)
        assert [r["accession_no"] for r in rows] == ["a"]

# ─── get_edgar_facets ────────────────────────────────────────────────────────
class TestGetEdgarFacets:
    def test_returns_distinct_sorted_values(self, fresh_db):
        seed.upsert_edgar_filing(_filing(
            accession_no="a", form_type="424B5",
            asset_class="auto loan", issuance_type="debt",
        ))
        seed.upsert_edgar_filing(_filing(
            accession_no="b", form_type="ABS-EE",
            asset_class="credit card", issuance_type="debt",
        ))
        seed.upsert_edgar_filing(_filing(
            accession_no="c", form_type="424B5",  # duplicate
            asset_class="auto loan",                # duplicate
            issuance_type="equity",
        ))

        facets = e.get_edgar_facets()
        assert facets["form_types"] == ["424B5", "ABS-EE"]
        assert facets["asset_classes"] == ["auto loan", "credit card"]
        assert facets["issuance_types"] == ["debt", "equity"]

    def test_empty_db_returns_empty_lists(self, fresh_db):
        facets = e.get_edgar_facets()
        assert facets == {
            "form_types": [], "asset_classes": [], "issuance_types": [],
        }
