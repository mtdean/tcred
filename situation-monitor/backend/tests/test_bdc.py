"""
Cover data/bdc.py — SEC BDC bulk-dataset ingest.

Strategy:
  * Pure helpers (`_sort_key`, `_safe_float`, `_norm`, `_edgar_filing_url`,
    `_compute_bdc_summary`) get direct-value assertions.
  * `_pick_primary_breakdown` exercised via a small DataFrame.
  * `_get_latest_bdc_zip_url` and `_list_all_bdc_zip_urls` with stubbed HTTP.
  * `_ingest_dataframe` (and the higher-level `fetch_bdc_data`) end-to-end:
    build a small in-memory SOI-shaped TSV ZIP, feed it through, assert rows
    landed in bdc_holdings + bdc_summary.
  * Query helpers (`get_bdc_summary`, `get_bdc_summary_latest_per_bdc`,
    `get_bdc_nonaccrual_trend`, `get_bdc_aggregate_trend`, `get_bdc_nonaccruals`)
    seeded directly via SQL.
"""

from __future__ import annotations

import io

import zipfile

import pandas as pd

import pytest

from cache import db

from data import bdc

NOW = "2026-05-29T12:00:00+00:00"

# ─── _edgar_filing_url ────────────────────────────────────────────────────────
class TestEdgarFilingUrl:
    def test_canonical_url(self):
        url = bdc._edgar_filing_url("1287750", "0001287750-25-000026")
        assert url == (
            "https://www.sec.gov/Archives/edgar/data/1287750/"
            "000128775025000026/0001287750-25-000026-index.htm"
        )

    def test_strips_leading_zeros_from_cik(self):
        url = bdc._edgar_filing_url("0001287750", "0001287750-25-000026")
        assert "/data/1287750/" in url

    @pytest.mark.parametrize("cik, adsh", [
        (None, "0001287750-25-000026"),
        ("1287750", None),
        ("", "0001287750-25-000026"),
        ("not-an-int", "0001287750-25-000026"),
        ("1287750", "too-short"),
        ("0", "0001287750-25-000026"),
    ])
    def test_invalid_inputs_return_none(self, cik, adsh):
        assert bdc._edgar_filing_url(cik, adsh) is None

# ─── _compute_bdc_summary ─────────────────────────────────────────────────────
def _holding(**overrides):
    base = {
        "fair_value": 1000.0,
        "cost_basis": 1000.0,
        "is_nonaccrual": 0,
        "investment_type": "",
        "company_name": "",
        "interest_rate": None,
    }
    base.update(overrides)
    return base

# ─── _get_latest_bdc_zip_url / _list_all_bdc_zip_urls ────────────────────────
# Discovery matches any /files/…_bdc.zip href (the SEC has moved the directory
# before); tests use the current live path.
TEST_BASE_PATH = (
    "/files/datastandardsinnovation/data/business-development-company-bdc-data-sets"
)

def _index_html(filenames: list[str]) -> str:
    links = "".join(
        f'<a href="{TEST_BASE_PATH}/{f}">{f}</a>' for f in filenames
    )
    return f"<html><body>{links}</body></html>"

# ─── _ingest_dataframe end-to-end ────────────────────────────────────────────
def _make_soi_df(rows: list[dict]) -> pd.DataFrame:
    """Build a SOI-shaped DataFrame with the columns the parser reads."""
    # The set of columns _ingest_dataframe touches.
    cols = [
        "adsh", "cik", "name", "ddate", "period", "filed",
        "Industry Sector Axis", "Investment Type Axis",
        "Investment Interest Rate",
        "Investment, Interest Rate, Paid in Kind",
        "Investment Owned, Net Assets, Percentage",
        "Investment Maturity Date",
        "Investment Owned, Cost", "Investment Owned, Fair Value",
        "Investment, Identifier Axis",
        "Investment, Issuer Name Axis",
        "Investment, Issuer Affiliation Axis",
        "Industry Sector Axis",  # duplicate keys are fine, set later
        "Financial Instrument Axis",
        "Fair Value Hierarchy and NAV Axis",
        "Valuation Approach and Technique Axis",
        "Consolidation Items Axis",
        "Investment Company, Nonconsolidated Subsidiary Axis",
        "Segments Axis",
    ]
    # de-dup preserving order
    seen = set()
    uniq_cols = []
    for c in cols:
        if c not in seen:
            uniq_cols.append(c)
            seen.add(c)
    # Build with defaults of "" so blank axis fields are explicit.
    out_rows = []
    for r in rows:
        row = {c: "" for c in uniq_cols}
        row.update(r)
        out_rows.append(row)
    return pd.DataFrame(out_rows, columns=uniq_cols).astype(object)

# ─── fetch_bdc_data end-to-end ────────────────────────────────────────────────
def _make_soi_tsv_bytes(rows: list[dict]) -> bytes:
    df = _make_soi_df(rows)
    buf = io.StringIO()
    df.to_csv(buf, sep="\t", index=False)
    return buf.getvalue().encode("utf-8")

def _make_zip_bytes(tsv_bytes: bytes, name: str = "SOI.tsv") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, tsv_bytes)
    return buf.getvalue()

# ─── Query helpers ────────────────────────────────────────────────────────────
def _seed_summary(cik: str, period: str, **fields) -> None:
    """Insert a bdc_summary row with sensible defaults."""
    base = {
        "id": f"{cik}_{period}",
        "cik": cik, "bdc_name": f"BDC-{cik}", "period": period,
        "adsh": None, "filed": None,
        "total_fair_value": 1000.0, "total_cost_basis": 1000.0,
        "nonaccrual_fv": 0.0, "nonaccrual_cost": 0.0,
        "nonaccrual_rate_fv": 0.0, "nonaccrual_rate_cost": 0.0,
        "pct_first_lien": None, "pct_second_lien": None, "pct_equity": None,
        "wa_interest_rate": None, "mark_to_cost": 1.0,
        "n_holdings": 5, "fetched_at": NOW,
    }
    base.update(fields)
    with db.get_conn() as conn:
        cols = ", ".join(base.keys())
        placeholders = ", ".join(f":{k}" for k in base.keys())
        conn.execute(
            f"INSERT OR REPLACE INTO bdc_summary ({cols}) VALUES ({placeholders})",
            base,
        )

class TestGetBdcSummary:
    def test_returns_latest_period_when_unspecified(self, fresh_db):
        _seed_summary("1", "2026-03-31", total_fair_value=100)
        _seed_summary("1", "2025-12-31", total_fair_value=200)
        _seed_summary("2", "2026-03-31", total_fair_value=300)
        rows = bdc.get_bdc_summary()
        assert {r["cik"] for r in rows} == {"1", "2"}
        assert all(r["period"] == "2026-03-31" for r in rows)
        # Sorted by NAV desc.
        assert rows[0]["cik"] == "2"

    def test_filters_to_specified_period(self, fresh_db):
        _seed_summary("1", "2026-03-31", total_fair_value=100)
        _seed_summary("1", "2025-12-31", total_fair_value=200)
        rows = bdc.get_bdc_summary(period="2025-12-31")
        assert [r["cik"] for r in rows] == ["1"]

    def test_attaches_filing_url_when_adsh_present(self, fresh_db):
        _seed_summary("1287750", "2026-03-31",
                      adsh="0001287750-25-000026")
        rows = bdc.get_bdc_summary()
        assert rows[0]["filing_url"] is not None
        assert "/Archives/edgar/data/1287750/" in rows[0]["filing_url"]

class TestGetBdcSummaryLatestPerBdc:
    def test_per_bdc_max_period(self, fresh_db):
        _seed_summary("1", "2026-03-31", total_fair_value=100)
        _seed_summary("1", "2025-12-31", total_fair_value=200)
        # BDC 2 has only the older quarter — should still appear.
        _seed_summary("2", "2025-12-31", total_fair_value=300)
        rows = bdc.get_bdc_summary_latest_per_bdc()
        by_cik = {r["cik"]: r["period"] for r in rows}
        assert by_cik == {"1": "2026-03-31", "2": "2025-12-31"}

    def test_excludes_zero_or_null_fv(self, fresh_db):
        _seed_summary("1", "2026-03-31", total_fair_value=0)
        rows = bdc.get_bdc_summary_latest_per_bdc()
        assert rows == []

@pytest.fixture(autouse=True)
def _small_trend_minimum(monkeypatch):
    """These tests seed a handful of BDCs; the real minimum (20) has its own test."""
    monkeypatch.setattr(bdc, "MIN_TREND_BDCS", 5)


class TestGetBdcNonaccrualTrend:
    def test_requires_at_least_5_bdcs_per_period(self, fresh_db):
        # 4 BDCs → period filtered out by HAVING.
        for i in range(4):
            _seed_summary(str(i), "2026-03-31", total_fair_value=1000,
                          nonaccrual_fv=10, nonaccrual_rate_fv=0.01)
        assert bdc.get_bdc_nonaccrual_trend() == []

        # Add a 5th — now period qualifies.
        _seed_summary("4", "2026-03-31", total_fair_value=1000, nonaccrual_fv=10,
                      nonaccrual_rate_fv=0.01)
        rows = bdc.get_bdc_nonaccrual_trend()
        assert len(rows) == 1
        r = rows[0]
        assert r["period"] == "2026-03-31"
        assert r["n_bdcs"] == 5
        assert r["avg_nonaccrual_rate"] == pytest.approx(50 / 5000)

    def test_rate_averages_reporters_only(self, fresh_db):
        # 5 reporters at 1% / 3% plus 3 big BDCs that don't report (NULL = unknown, not 0%).
        for i, rate in enumerate([0.01, 0.01, 0.03, 0.03, 0.01]):
            _seed_summary(str(i), "2026-03-31", total_fair_value=1000,
                          nonaccrual_fv=rate * 1000, nonaccrual_rate_fv=rate)
        for i in range(5, 8):
            _seed_summary(str(i), "2026-03-31", total_fair_value=50000,
                          nonaccrual_fv=None, nonaccrual_rate_fv=None)
        r = bdc.get_bdc_nonaccrual_trend()[0]
        assert r["n_bdcs"] == 8 and r["n_nonaccrual"] == 5
        assert r["avg_nonaccrual_rate"] == pytest.approx(0.018)

    def test_rate_null_when_few_of_many_report(self, fresh_db):
        # 6 reporters out of 50 BDCs (12%): too thin to average.
        for i in range(50):
            _seed_summary(str(i), "2025-12-31", total_fair_value=1000,
                          nonaccrual_rate_fv=0.02 if i < 6 else None)
        r = bdc.get_bdc_nonaccrual_trend()[0]
        assert r["n_nonaccrual"] == 6 and r["avg_nonaccrual_rate"] is None

    def test_rate_null_below_5_reporters(self, fresh_db):
        for i in range(6):
            _seed_summary(str(i), "2026-03-31", total_fair_value=1000,
                          nonaccrual_rate_fv=0.02 if i < 4 else None)
        r = bdc.get_bdc_nonaccrual_trend()[0]
        assert r["n_nonaccrual"] == 4 and r["avg_nonaccrual_rate"] is None

class TestGetBdcAggregateTrend:
    def test_aggregates_per_period(self, fresh_db):
        for i in range(5):
            _seed_summary(str(i), "2026-03-31", total_fair_value=1000,
                          total_cost_basis=1000,
                          wa_interest_rate=8.0,
                          pct_first_lien=0.6, pct_second_lien=0.2,
                          pct_equity=0.2)
        rows = bdc.get_bdc_aggregate_trend()
        assert len(rows) == 1
        r = rows[0]
        assert r["n_bdcs"] == 5
        assert r["mark_to_cost"] == pytest.approx(1.0)
        assert r["wa_interest_rate"] == pytest.approx(8.0)
        assert r["pct_first_lien"] == pytest.approx(0.6)
        assert r["pct_second_lien"] == pytest.approx(0.2)
        assert r["pct_equity"] == pytest.approx(0.2)

    def test_skips_periods_below_5_bdcs(self, fresh_db):
        for i in range(3):
            _seed_summary(str(i), "2026-03-31", total_fair_value=1000)
        assert bdc.get_bdc_aggregate_trend() == []

class TestGetBdcNonaccruals:
    def test_returns_latest_period_nonaccruals(self, fresh_db):
        with db.get_conn() as conn:
            for i, period in enumerate(["2025-12-31", "2026-03-31"]):
                conn.execute(
                    "INSERT INTO bdc_holdings(id, adsh, cik, bdc_name, "
                    "period, company_name, cost_basis, fair_value, "
                    "is_nonaccrual, fetched_at) "
                    "VALUES(?, 'x', '1', 'ARCC', ?, ?, 100, 80, 1, ?)",
                    (f"h{i}", period, f"NA-{period}", NOW),
                )
            # A non-NA row that should be excluded.
            conn.execute(
                "INSERT INTO bdc_holdings(id, adsh, cik, bdc_name, period, "
                "company_name, cost_basis, fair_value, is_nonaccrual, "
                "fetched_at) VALUES('h2', 'x', '1', 'ARCC', '2026-03-31', "
                "'Healthy', 200, 200, 0, ?)",
                (NOW,),
            )
        out = bdc.get_bdc_nonaccruals()
        # Only the latest period (2026-03-31) and only is_nonaccrual=1.
        assert {r["company_name"] for r in out} == {"NA-2026-03-31"}

    def test_limit_caps_results(self, fresh_db):
        with db.get_conn() as conn:
            for i in range(5):
                conn.execute(
                    "INSERT INTO bdc_holdings(id, adsh, cik, bdc_name, "
                    "period, company_name, cost_basis, fair_value, "
                    "is_nonaccrual, fetched_at) "
                    "VALUES(?, 'x', '1', 'ARCC', '2026-03-31', ?, ?, 50, 1, ?)",
                    (f"h{i}", f"NA-{i}", 100.0 + i, NOW),
                )
        out = bdc.get_bdc_nonaccruals(limit=2)
        assert len(out) == 2

# ─── get_watch_list ──────────────────────────────────────────────────────────
class TestGetWatchList:
    def test_returns_yaml_watch_list(self):
        # Reads config/data_sources.yaml — verify the returned list is non-empty
        # and each entry has the documented shape.
        items = bdc.get_watch_list()
        assert isinstance(items, list)
        assert items, "expected at least one BDC in the watch list"
        for entry in items:
            assert "cik" in entry
            assert "name" in entry

# ─── _attach_filing_url ───────────────────────────────────────────────────────
class TestAttachFilingUrl:
    def test_no_adsh_yields_null_url(self):
        out = bdc._attach_filing_url({"cik": "1287750", "adsh": None})
        assert out["filing_url"] is None

    def test_present_adsh_yields_canonical_url(self):
        out = bdc._attach_filing_url({
            "cik": "1287750", "adsh": "0001287750-25-000026",
        })
        assert out["filing_url"] is not None
        assert "0001287750-25-000026-index.htm" in out["filing_url"]

# ─── get_bdc_sector_trend ─────────────────────────────────────────────────────
def _seed_industry(conn, cik, name, period, sector, cost, fv):
    import hashlib as _h
    conn.execute(
        "INSERT OR REPLACE INTO bdc_industry "
        "(id, cik, bdc_name, period, industry_raw, sector, cost_basis, "
        " fair_value, fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (_h.sha256(f"{cik}|{period}|{sector}".encode()).hexdigest()[:16],
         cik, name, period, sector, sector, cost, fv, NOW),
    )

class TestSectorTrend:
    def test_aggregates_and_share(self, fresh_db):
        with db.get_conn() as conn:
            # 6 BDCs so the >=5-BDC period filter passes.
            for i in range(1, 7):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-03-31",
                               "Software & Tech", 100, 95)
            for i in range(1, 4):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-03-31",
                               "Healthcare", 100, 102)
        rows = bdc.get_bdc_sector_trend(min_bdcs=3)
        by_sector = {r["sector"]: r for r in rows}
        sw = by_sector["Software & Tech"]
        assert sw["n_bdcs"] == 6
        assert sw["mark_to_cost"] == pytest.approx(0.95)
        assert sw["fv_share"] == pytest.approx(570 / (570 + 306))
        hc = by_sector["Healthcare"]
        assert hc["mark_to_cost"] == pytest.approx(1.02)

    def test_thin_sectors_and_periods_dropped(self, fresh_db):
        with db.get_conn() as conn:
            # Good period: 5 BDCs in Software, 2 in Healthcare (thin).
            for i in range(1, 6):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-03-31",
                               "Software & Tech", 100, 95)
            for i in range(1, 3):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-03-31",
                               "Healthcare", 100, 100)
            # Off-cycle period with a single BDC → dropped entirely.
            _seed_industry(conn, "9", "BDC9", "2026-02-28",
                           "Software & Tech", 100, 100)
        rows = bdc.get_bdc_sector_trend(min_bdcs=3)
        assert {r["period"] for r in rows} == {"2026-03-31"}
        assert {r["sector"] for r in rows} == {"Software & Tech"}

    def test_mark_ignores_one_sided_rows(self, fresh_db):
        with db.get_conn() as conn:
            for i in range(1, 6):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-03-31",
                               "Software & Tech", 100, 90)
            # FV-only row (no cost) must not enter the mark ratio.
            _seed_industry(conn, "7", "BDC7", "2026-03-31",
                           "Software & Tech", None, 1000)
        rows = bdc.get_bdc_sector_trend(min_bdcs=3)
        sw = [r for r in rows if r["sector"] == "Software & Tech"][0]
        assert sw["mark_to_cost"] == pytest.approx(0.90)
        assert sw["total_fv"] == 1450  # FV-only row still counts toward FV

# ─── get_bdc_sector_details ──────────────────────────────────────────────────
class TestSectorDetails:
    def test_per_bdc_rows_with_deltas(self, fresh_db):
        with db.get_conn() as conn:
            for period, fv in (("2026-03-31", 99.0), ("2026-06-30", 96.0)):
                for i in range(1, 7):
                    _seed_industry(conn, str(i), f"BDC{i}", period,
                                   "Software & Tech", 100, fv)
        out = bdc.get_bdc_sector_details()
        assert out["latest_period"] == "2026-06-30"
        assert out["prior_period"] == "2026-03-31"
        rows = out["sectors"]["Software & Tech"]
        assert len(rows) == 6
        assert rows[0]["mark_to_cost"] == pytest.approx(0.96)
        assert rows[0]["delta_bps"] == pytest.approx(-300, abs=1)

    def test_single_period_has_null_deltas(self, fresh_db):
        with db.get_conn() as conn:
            for i in range(1, 7):
                _seed_industry(conn, str(i), f"BDC{i}", "2026-06-30",
                               "Healthcare", 100, 101)
        out = bdc.get_bdc_sector_details()
        assert out["prior_period"] is None
        assert out["sectors"]["Healthcare"][0]["delta_bps"] is None

    def test_empty_db(self, fresh_db):
        out = bdc.get_bdc_sector_details()
        assert out == {"latest_period": None, "prior_period": None, "sectors": {}}


class TestScaleOutliers:
    def test_wrong_scale_quarter_left_out_of_trends(self, fresh_db):
        for i in range(6):
            for q, period in enumerate(["2025-12-31", "2026-03-31", "2026-06-30"]):
                fv = 1000.0 * (1000 if (i == 0 and q == 1) else 1)  # BDC 0 files one quarter 1000x too big
                _seed_summary(str(i), period, id=f"{i}_{period}", total_fair_value=fv, total_cost_basis=fv)
        agg = {r["period"]: r for r in bdc.get_bdc_aggregate_trend()}
        assert agg["2026-03-31"]["total_fv"] == pytest.approx(5000)
        assert agg["2026-03-31"]["n_bdcs"] == 5
        assert agg["2025-12-31"]["total_fv"] == pytest.approx(6000)

    def test_wrong_scale_cost_does_not_drag_mark(self, fresh_db):
        for i in range(5):
            _seed_summary(str(i), "2024-09-30", total_fair_value=1000, total_cost_basis=1000, mark_to_cost=1.0)
        _seed_summary("9", "2024-09-30", total_fair_value=900, total_cost_basis=46700, mark_to_cost=900 / 46700)
        r = bdc.get_bdc_aggregate_trend()[0]
        assert r["mark_to_cost"] == pytest.approx(1.0)


def test_trend_default_minimum_skips_thin_periods(fresh_db, monkeypatch):
    monkeypatch.setattr(bdc, "MIN_TREND_BDCS", 20)
    for i in range(19):
        _seed_summary(str(i), "2022-03-31", total_fair_value=1000)
    for i in range(20):
        _seed_summary(str(i), "2022-06-30", total_fair_value=1000)
    assert [r["period"] for r in bdc.get_bdc_aggregate_trend()] == ["2022-06-30"]
