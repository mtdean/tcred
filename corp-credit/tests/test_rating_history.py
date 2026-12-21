import pandas as pd

from corpcredit.sources import rating_history as R

XML = b"""<?xml version="1.0"?><xbrli:xbrl xmlns:r="http://xbrl.sec.gov/ratings/2015-03-31" xmlns:xbrli="http://www.xbrl.org/2003/instance">
<r:ROCRA><r:OD><r:OSC>Corporate</r:OSC><r:OBNAME>ACME WIDGETS, INC</r:OBNAME><r:OI>PRIN_1</r:OI>
<r:ORD><r:R>B+</r:R><r:RAD>2022-07-22</r:RAD><r:RAC>NW</r:RAC><r:WST>Stable</r:WST><r:RTT>Long-term</r:RTT></r:ORD>
<r:ORD><r:R>B</r:R><r:RAD>2023-07-21</r:RAD><r:RAC>DG</r:RAC><r:RTT>Long-term</r:RTT></r:ORD>
<r:ORD><r:R>A-2</r:R><r:RAD>2023-07-21</r:RAD><r:RTT>Short-term</r:RTT></r:ORD>
<r:ORD><r:R>B</r:R><r:RAD>2024-07-21</r:RAD><r:OAN>Affirm</r:OAN><r:RTT>Long-term</r:RTT></r:ORD>
</r:OD></r:ROCRA></xbrli:xbrl>"""


def test_parse_obligor_actions_long_term_only():
    rows = R.parse_file(XML, "egan_jones")
    assert [(r["rating"], r["action"]) for r in rows] == [("B+", "new"), ("B", "downgrade"), ("B", "affirm")]
    assert rows[0]["obligor_name"] == "ACME WIDGETS, INC" and rows[0]["rating_type"] == "issuer"


def test_letter_bucket():
    assert [R.letter_bucket(x) for x in ("BB+", "B-", "CCC-", "CC", "SD", "NR", "AAA", "")] == ["BB", "B", "CCC", "CCC", "D", "NR", "AAA", None]


def test_transition_counts_filing_as_default():
    ev = pd.DataFrame({"obligor": ["a", "a", "b", "b"], "date": pd.to_datetime(["2020-03-01", "2021-06-01", "2020-03-01", "2021-05-01"]),
                       "bucket": ["B", "NR", "B", "B"], "norm": ["acme", "acme", "beta", "beta"]})
    m = R.transition_matrix(ev, 2021, 2021, pd.DataFrame({"norm": ["acme"], "date": pd.to_datetime(["2021-02-01"])})).set_index("to")
    assert m.loc["D", "share"] == 0.5 and m.loc["B", "share"] == 0.5   # withdrawal after a filing counts as default
