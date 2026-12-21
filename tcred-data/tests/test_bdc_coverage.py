"""BDC parsing fixes (2026-12-21): holdings axis choice, reported non-accrual facts, honest unknowns.

Before: 52 of 166 BDCs were read from affiliation subtotals (3-5 "holdings"), non-accrual was 0% for
everyone but one filer, and a fund with no lien wording read "0% first lien".
"""
import io
import zipfile

import pytest

from tcreddata import bdc
from tcreddata import store as db
from tests.test_bdc import _holding, _make_soi_df

CIK = "0001234567"


def _row(ident="", affil="", cost="100", fv="100", adsh="0001-26-000001", **kw):
    r = {"adsh": adsh, "cik": CIK, "name": "Test BDC", "ddate": "2026-09-30", "period": "2026-09-30",
         "filed": "2026-11-05", "Investment, Identifier Axis": ident,
         "Investment, Issuer Affiliation Axis": affil,
         "Investment Owned, Cost": cost, "Investment Owned, Fair Value": fv}
    r.update(kw)
    return r


def _summary():
    with db.get_conn() as conn:
        return dict(conn.execute("SELECT * FROM bdc_summary").fetchone())


class TestHoldingsAxis:
    def test_identifier_plus_affiliation_rows_are_the_holdings(self, fresh_db):
        rows = [_row(ident=f"Issuer {i} | First lien", affil="Non-Affiliated Issuer") for i in range(6)]
        # affiliation-only subtotals the old rule picked as "holdings"
        rows += [_row(affil="Investment, Unaffiliated Issuer", cost="500", fv="500"),
                 _row(affil="Investment, Affiliated Issuer", cost="50", fv="50")]
        bdc._ingest_dataframe(_make_soi_df(rows))
        s = _summary()
        assert s["n_holdings"] == 6
        assert s["total_fair_value"] == 600
        assert s["pct_first_lien"] == pytest.approx(1.0)

    def test_only_latest_filing_per_date(self, fresh_db):
        old = [_row(ident=f"Issuer {i}", adsh="0001-26-000001", filed="2026-11-05") for i in range(5)]
        new = [_row(ident=f"Issuer {i}", adsh="0001-26-000009", filed="2026-11-20") for i in range(5)]
        bdc._ingest_dataframe(_make_soi_df(old + new))
        s = _summary()
        assert s["n_holdings"] == 5 and s["total_fair_value"] == 500


class TestReparse:
    def test_reingest_replaces_stale_holdings(self, fresh_db):
        bdc._ingest_dataframe(_make_soi_df([_row(affil="Investment, Unaffiliated Issuer", cost="500", fv="500")]))
        bdc._ingest_dataframe(_make_soi_df([_row(ident=f"Issuer {i}") for i in range(5)]))
        with db.get_conn() as conn:
            names = {r[0] for r in conn.execute("SELECT company_name FROM bdc_holdings")}
        assert names == {f"Issuer {i}" for i in range(5)}


class TestNonaccrual:
    def test_unknown_is_null_not_zero(self):
        out = bdc._compute_bdc_summary([_holding()], "X", "1", "2026-09-30")
        assert out["nonaccrual_rate_fv"] is None and out["nonaccrual_fv"] is None

    def test_reported_rate_wins(self):
        out = bdc._compute_bdc_summary([_holding(fair_value=1000)], "X", "1", "2026-09-30",
                                       reported={"rate_fv": 0.021, "rate_cost": 0.03})
        assert out["nonaccrual_rate_fv"] == pytest.approx(0.021)
        assert out["nonaccrual_fv"] == pytest.approx(21)
        assert out["nonaccrual_rate_cost"] == pytest.approx(0.03)

    def test_reported_amount_over_our_total(self):
        out = bdc._compute_bdc_summary([_holding(fair_value=1000, cost_basis=1000)], "X", "1", "2026-09-30",
                                       reported={"fv": 40.0})
        assert out["nonaccrual_rate_fv"] == pytest.approx(0.04)
        assert out["nonaccrual_rate_cost"] is None

    def test_implausible_rate_ignored(self):
        out = bdc._compute_bdc_summary([_holding()], "X", "1", "2026-09-30", reported={"rate_fv": 0.9})
        assert out["nonaccrual_rate_fv"] is None

    @pytest.mark.parametrize("tag,uom,kind", [
        ("PercentageOfNonAccrualInvestmentAtFairValue", "pure", "rate_fv"),
        ("PercentageOfNonAccrualInvestmentAtAmortizedCost", "pure", "rate_cost"),
        ("InvestmentOwnedNonaccrualStatusAtFairValue", "USD", "fv"),
        ("InvestmentOwnedNonaccrualAmortizedCost", "USD", "cost"),
        ("FinancingReceivableRecordedInvestmentNonaccrualStatus", "USD", "cost"),
        ("IncomeFromInvestmentsOnNonAccrual", "USD", None),
        ("FinancingReceivableNonAccrualNumberOfLoans", "pure", None),
        ("InvestmentOwnedAtFairValue", "USD", None),
    ])
    def test_tag_classification(self, tag, uom, kind):
        assert bdc._classify_nonaccrual_tag(tag, uom) == kind

    def test_reads_num_tsv_current_period_undimensioned(self):
        sub = "adsh\tcik\tperiod\nA1\t0001234567\t20260930\n"
        num = ("adsh\ttag\tversion\tddate\tqtrs\tuom\tsegments\tdimn\tvalue\tfootnote\tfootlen\n"
               "A1\tPercentageOfNonAccrualInvestmentAtFairValue\tx\t20260930\t0\tpure\t\t0\t0.021\t\t0\n"
               "A1\tPercentageOfNonAccrualInvestmentAtFairValue\tx\t20250930\t0\tpure\t\t0\t0.5\t\t0\n"
               "A1\tInvestmentOwnedAtFairValue\tx\t20260930\t0\tUSD\tFinancialInstrumentAxis=NonAccrual;\t1\t9\t\t0\n"
               "A1\tInvestmentOwnedAtFairValue\tx\t20260930\t0\tUSD\t\t0\t1000\t\t0\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("datasets/sub.tsv", sub)
            z.writestr("datasets/num.tsv", num)
        with zipfile.ZipFile(buf) as z:
            assert bdc._reported_nonaccrual(z) == {
                ("1234567", "2026-09-30"): {"rate_fv": 0.021, "total_fv": 1000.0},
                ("1234567", "2025-09-30"): {"rate_fv": 0.5},  # the comparative, under its own date
            }

    def test_ingest_attaches_reported_facts(self, fresh_db):
        df = _make_soi_df([_row(ident=f"Issuer {i}") for i in range(5)])
        df.attrs["reported_nonaccrual"] = {("1234567", "2026-09-30"): {"rate_fv": 0.012}}
        bdc._ingest_dataframe(df)
        assert _summary()["nonaccrual_rate_fv"] == pytest.approx(0.012)


class TestLienAndMark:
    def test_lien_null_when_little_is_classified(self):
        out = bdc._compute_bdc_summary(
            [_holding(fair_value=900, company_name="Acme Corp"),
             _holding(fair_value=100, company_name="Acme Warrants")], "X", "1", "2026-09-30")
        assert out["pct_first_lien"] is None and out["pct_equity"] is None

    def test_mark_uses_holdings_with_both_values(self):
        out = bdc._compute_bdc_summary(
            [_holding(fair_value=95, cost_basis=100), _holding(fair_value=400, cost_basis=None)],
            "X", "1", "2026-09-30")
        assert out["mark_to_cost"] == pytest.approx(0.95)


def test_percent_rates_normalised():
    assert bdc._rate("9.5") == pytest.approx(0.095)
    assert bdc._rate("0.0875") == pytest.approx(0.0875)
    assert bdc._rate("") is None


class TestReportedTotals:
    def test_reported_total_overrides_double_counted_sum(self):
        hs = [_holding(fair_value=100, cost_basis=100) for _ in range(5)]
        hs.append(_holding(fair_value=500, cost_basis=500, company_name="Affiliated Investments"))  # subtotal
        out = bdc._compute_bdc_summary(hs, "X", "1", "2026-09-30",
                                       reported={"total_fv": 500.0, "total_cost": 520.0})
        assert out["total_fair_value"] == 500 and out["total_cost_basis"] == 520
        assert out["mark_to_cost"] == pytest.approx(500 / 520)

    def test_close_sum_keeps_holdings_totals(self):
        hs = [_holding(fair_value=100, cost_basis=100) for _ in range(5)]
        out = bdc._compute_bdc_summary(hs, "X", "1", "2026-09-30", reported={"total_fv": 520.0})
        assert out["total_fair_value"] == 500

    def test_totals_read_from_num_tsv(self):
        sub = "adsh\tcik\tperiod\nA1\t0001234567\t20260930\n"
        num = ("adsh\ttag\tversion\tddate\tqtrs\tuom\tsegments\tdimn\tvalue\tfootnote\tfootlen\n"
               "A1\tInvestmentOwnedAtFairValue\tx\t20260930\t0\tUSD\t\t0\t1000\t\t0\n"
               "A1\tInvestmentOwnedAtCost\tx\t20260930\t0\tUSD\t\t0\t1100\t\t0\n"
               "A1\tInvestmentOwnedAtFairValue\tx\t20260930\t0\tUSD\tIndustrySectorAxis=X;\t1\t50\t\t0\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("datasets/sub.tsv", sub)
            z.writestr("datasets/num.tsv", num)
        with zipfile.ZipFile(buf) as z:
            assert bdc._reported_nonaccrual(z) == {("1234567", "2026-09-30"): {"total_fv": 1000.0, "total_cost": 1100.0}}


def test_lien_shares_use_holdings_not_reported_total():
    hs = [_holding(fair_value=600, investment_type="First Lien"), _holding(fair_value=400, investment_type="Second Lien")]
    out = bdc._compute_bdc_summary(hs, "X", "1", "2026-09-30", reported={"total_fv": 500.0})
    assert out["total_fair_value"] == 500
    assert out["pct_first_lien"] == pytest.approx(0.6) and out["pct_second_lien"] == pytest.approx(0.4)
