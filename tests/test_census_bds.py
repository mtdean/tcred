import pandas as pd

from corpcredit.sources.census_bds import death_rates


def test_death_rate_uses_prior_year_firms():
    d = pd.DataFrame({"year": ["2019", "2020", "2021"], "sector": "72", "fsize": "a) 1 to 4", "firms": ["100", "90", "95"], "firmdeath_firms": ["10", "18", "9"]})
    r = death_rates(d, "fsize").set_index("year")["rate"]
    assert round(r[2020], 6) == 18.0 and round(r[2021], 6) == 10.0      # 18 / 100, 9 / 90
    assert round(r[2019], 6) == round(100 * 10 / 110, 6)                # first year: deaths / (firms + deaths)
    assert death_rates(d, "fsize")["code"].iloc[0] == "a"
