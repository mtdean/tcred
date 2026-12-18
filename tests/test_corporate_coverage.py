"""Corporate interest coverage by firm size (Census QFR): sheet parsing, ratio
arithmetic, the floating-rate channel on a cached QFR extract, scenarios, and
the TCRED block. No network."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.base import Panel
from macrobot.data.census_qfr import parse_quarter_sheet
from macrobot.models.credit.corporate_coverage import (
    CorporateCoverageModel,
    class_metrics,
)

FIXTURE = Path(__file__).parent / "fixtures" / "qfr_manufacturing_by_size.csv"
SMALLER = ("01", "02", "03", "06", "07", "08")


@pytest.fixture(scope="module")
def fitted() -> CorporateCoverageModel:
    frame = pd.read_csv(FIXTURE, comment="#", index_col=0, parse_dates=True)
    return CorporateCoverageModel().fit(Panel(frame=frame, source="fixture"))


def test_parse_quarter_sheet():
    sheet = pd.DataFrame([
        ["QUARTER & YEAR", "2Q 2024", "2Q 2024"],
        ["INDUSTRY CODE", "TMFG", "TMFG"],
        ["ASSET SIZE CODE", "1", "10"],
        ["OPERINC", 3873, 149417],
        ["INTEXP", 227, 39663],
    ])
    long = parse_quarter_sheet(sheet)
    assert set(long["size"]) == {"01", "10"}
    assert long["quarter"].iloc[0] == pd.Timestamp("2024-06-30")
    assert long.set_index(["size", "item"]).loc[("10", "INTEXP"), "value"] == 39663


def test_class_metrics_arithmetic():
    idx = pd.date_range("2020-03-31", periods=5, freq="QE")
    g = pd.DataFrame({"OPERINC": 30.0, "DEPREC": 10.0, "INTEXP": 5.0,
                      "LTBNKDEBT": 300.0, "LTBNDDEBT": 100.0}, index=idx)
    m = class_metrics(g).iloc[-1]
    assert m["icr"] == pytest.approx(160 / 20)
    assert m["leverage"] == pytest.approx(400 / 160)
    assert m["rate_pct"] == pytest.approx(5.0)
    assert m["bank_share"] == pytest.approx(0.75)


def test_reproduce_passes():
    assert CorporateCoverageModel().reproduce().passed


def test_floating_rate_channel(fitted):
    """Ippolito, Ozdagli & Perez-Orive (2018): more bank (floating) debt, more
    pass-through of policy rates to interest expense."""
    lat = fitted.latest().set_index("class")
    big = fitted.betas["10"][0]
    smaller = [fitted.betas[c][0] for c in SMALLER]
    assert np.mean(smaller) > 1.6 * big
    assert lat.loc["10", "bank_share"] < 0.25 < min(lat.loc[list(SMALLER), "bank_share"])
    assert all(fitted.betas[c][1] > 3 for c in (*SMALLER, "10"))
    # 2021Q4 → 2024Q4: interest rates paid rose more for the smaller classes
    rise = {c: fitted.metrics[c]["rate_pct"].loc["2024-12-31"]
            - fitted.metrics[c]["rate_pct"].loc["2021-12-31"] for c in (*SMALLER, "10")}
    assert np.median([rise[c] for c in SMALLER]) > 1.5 * rise["10"]


def test_middle_market_aggregate_and_scenarios(fitted):
    lat = fitted.latest().set_index("class")
    icrs = lat.loc[["06", "07", "08"], "icr"]
    assert icrs.min() <= lat.loc["MM", "icr"] <= icrs.max()
    sc = fitted.scenarios()
    mm = sc[(sc["class"] == "MM") & (sc["ebitda_shock_pct"] == 0.0)].sort_values("rate_shock_pp")
    assert mm["icr"].is_monotonic_decreasing
    base = sc[(sc["class"] == "MM") & (sc["rate_shock_pp"] == 0.0)
              & (sc["ebitda_shock_pct"] == 0.0)]["icr"].iloc[0]
    assert base == pytest.approx(lat.loc["MM", "icr"])
    f = fitted.forecast().frame.set_index("variable")["point"]
    assert f["cc_mm_icr_stress"] < f["cc_mm_icr"]


def test_tcred_block(tmp_path, fitted):
    from macrobot.reporting.tcred import corporate_coverage_block

    assert corporate_coverage_block(tmp_path) is None
    for name, art in fitted.artifacts().items():
        art.to_csv(tmp_path / f"{name}.csv")
    block = corporate_coverage_block(tmp_path)
    assert {r["class"] for r in block["latest"]} >= {"MM", "10", "01"}
    assert block["history"]["MM"] and block["stress"] == {"rate_pp": 2.0, "ebitda_pct": -15.0}
