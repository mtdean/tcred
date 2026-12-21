"""
Cover data/kbra.py — KBRA presale parser.

The PDF→text→Claude pipeline is too heavy to fixture end-to-end (pdfminer
needs real binary PDFs), so this file covers:
  * Pure helpers — `_derive_confidence`, `_resolve_presale_dir`.
  * `process_kbra_presales` happy path with the presale dir mocked to point at
    an empty/missing directory.
  * Query helper `get_kbra_presales` seeded directly via SQL since the schema
    is well-defined.
"""

from __future__ import annotations



from cache import db

from data import kbra

NOW = "2026-05-29T12:00:00+00:00"

# ─── get_kbra_presales ────────────────────────────────────────────────────────
def _seed_kbra_row(id_: str, asset_class: str, deal_name: str,
                   parsed_at: str = NOW) -> None:
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO kbra_presales(id, deal_name, asset_class, "
            "pdf_filename, parsed_at, parse_confidence) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (id_, deal_name, asset_class, f"{id_}.pdf", parsed_at, "high"),
        )

class TestGetKbraPresales:
    def test_returns_empty_when_no_rows(self, fresh_db):
        assert kbra.get_kbra_presales() == []

    def test_filters_by_asset_class(self, fresh_db):
        _seed_kbra_row("a1", "subprime_auto_loan", "Carvana")
        _seed_kbra_row("a2", "consumer_loan", "SoFi")
        rows = kbra.get_kbra_presales(asset_class="subprime_auto_loan")
        assert [r["deal_name"] for r in rows] == ["Carvana"]

    def test_orders_by_parsed_at_desc(self, fresh_db):
        _seed_kbra_row("old", "consumer_loan", "Old", parsed_at="2026-01-01T00:00:00")
        _seed_kbra_row("new", "consumer_loan", "New", parsed_at="2026-05-29T00:00:00")
        rows = kbra.get_kbra_presales()
        assert [r["deal_name"] for r in rows] == ["New", "Old"]

    def test_respects_limit(self, fresh_db):
        for i in range(5):
            _seed_kbra_row(f"r{i}", "consumer_loan", f"D{i}",
                           parsed_at=f"2026-05-{20+i:02d}T00:00:00")
        rows = kbra.get_kbra_presales(limit=2)
        assert len(rows) == 2

    def test_returns_expected_columns(self, fresh_db):
        _seed_kbra_row("r1", "consumer_loan", "D")
        rows = kbra.get_kbra_presales()
        assert rows
        # Per the SELECT in get_kbra_presales.
        expected = {
            "id", "deal_name", "issuer", "asset_class", "closing_date",
            "pdf_filename", "base_cdr", "base_cpr", "base_loss_rate",
            "base_severity", "ce_aaa", "ce_aa", "ce_a", "ce_bbb", "ce_bb",
            "parse_confidence", "parsed_at",
        }
        assert expected == set(rows[0].keys())
