"""
Tests for data/trust_performance.py — 10-D master-trust performance parser.

Parser fixtures are synthetic but mirror the real label/layout variants seen
in the May-2026 filings of each trust family:
  * BA      — headline "60+-Day Delinquency Rate", "Net Charge-Offs as a
              percentage of Average Principal Receivables"
  * Chase   — "Net Losses as a percentage of Average Pool Balance", bucket
              table with per-bucket percentages
  * Citi    — dollar-amount buckets + "Current" balance, "Credit Loss
              Component" as the only loss-rate disclosure
  * WFN     — "60+ days delinquent" summary row alongside granular buckets
  * WF      — "30 to 59 Days Delinquent" with accounts-% before receivables-%
"""

from __future__ import annotations



from data import trust_performance as tp
from tests import seed

def _html(body: str) -> str:
    return f"<html><body>{body}</body></html>"

def _cells(*vals) -> str:
    return "".join(f"<td>{v}</td>" for v in vals)

# ─── discovery / fetch flow ──────────────────────────────────────────────────
def _efts_hit(adsh, doc, name, cik, period="2026-04-30", filed="2026-05-15"):
    return {
        "_id": f"{adsh}:{doc}",
        "_source": {
            "adsh": adsh,
            "display_names": [f"{name}  (CIK {cik:010d})"],
            "period_ending": period,
            "file_date": filed,
        },
    }

REPORT_HTML = (
    "<p>60+-Day Delinquency Rate</p><p>0.96%</p>"
    "<p>Net Charge-Off Rate</p><p>2.39%</p>"
)

class TestSegmentFilter:
    def _seed(self, segment, trust, period="2026-08-31"):
        seed.upsert_trust_performance({
            "accession_no": f"acc-{trust}-{period}", "cik": 1,
            "trust_name": trust, "segment": segment, "period_end": period,
            "filed_at": period, "metric": "delinq_30plus_rate", "value": 1.0,
            "url": "http://x", "fetched_at": "2026-09-18T00:00:00Z",
        })

    def test_segment_filters_rows(self, fresh_db):
        self._seed("credit_card", "CHASE ISSUANCE TRUST")
        self._seed("auto", "SANTANDER DRIVE AUTO RECEIVABLES TRUST 2024-1")
        card = tp.get_trust_performance(segment="credit_card")
        auto = tp.get_trust_performance(segment="auto")
        assert {r["trust_name"] for r in card} == {"CHASE ISSUANCE TRUST"}
        assert {r["trust_name"] for r in auto} == {"SANTANDER DRIVE AUTO RECEIVABLES TRUST 2024-1"}

    def test_latest_carries_segment(self, fresh_db):
        self._seed("auto", "EXETER AUTOMOBILE RECEIVABLES TRUST 2025-2")
        latest = tp.get_trust_performance_latest(segment="auto")
        assert latest[0]["segment"] == "auto"


def test_latest_pivots_metrics_per_trust(fresh_db):
    for period, acc, value in [
        ("2026-03-31", "acc-1", 2.50),
        ("2026-04-30", "acc-2", 2.39),
    ]:
        seed.upsert_trust_performance(
            {
                "accession_no": acc, "cik": 1, "trust_name": "BA Trust",
                "segment": "credit_card", "period_end": period,
                "filed_at": period, "metric": "net_charge_off_rate",
                "value": value, "url": "u", "fetched_at": "t",
            }
        )
    latest = tp.get_trust_performance_latest()
    assert len(latest) == 1
    assert latest[0]["period_end"] == "2026-04-30"
    assert latest[0]["metrics"] == {"net_charge_off_rate": 2.39}
