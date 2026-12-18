from corpcredit.sources.snc import parse_appendix_b


def test_parse_appendix_b_rows():
    text = """Year Substandard Doubtful Loss SM +
1989 $24.0 $18.5 $3.5 $0.9 $22.9 $46.9 $692 $245
2009 $195.3 $337.1 $56.4 $53.3 $446.8 $642.1 $2,881 $1,563
Note: Figures may not add to totals due to rounding."""
    d = parse_appendix_b(text).set_index("year")
    assert list(d.index) == [1989, 2009]
    assert d.loc[2009, "criticized"] == 642.1 and d.loc[2009, "committed"] == 2881.0 and d.loc[1989, "special_mention"] == 24.0
