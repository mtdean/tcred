"""International panel: combining sources, failure isolation, coverage freshness (offline)."""
from __future__ import annotations

import pandas as pd

from macrobot.data.intl import panel as P
from macrobot.data.intl.base import IntlSource


class Stub(IntlSource):
    def __init__(self, name: str, rows: list[tuple], tmp, fail: bool = False) -> None:
        self.name = name
        super().__init__(cache_dir=tmp)
        self.rows, self.fail = rows, fail

    def _build_tidy(self) -> pd.DataFrame:
        if self.fail:
            raise ConnectionError("down")
        cols = ["series_id", "country", "sector", "concept", "unit", "period", "value"]
        df = pd.DataFrame(self.rows, columns=cols)
        df["period"] = pd.to_datetime(df["period"])
        df["source"] = self.name
        return df


def _sources(tmp):
    a = Stub("a", [("A_DSR_NFC_FR", "FR", "NFC", "dsr", "pct", "2026-06-30", 20.0),
                   ("A_DSR_HH_FR", "FR", "HH", "dsr", "pct", "2026-06-30", 6.0),
                   ("A_DSR_NFC_JP", "JP", "NFC", "dsr", "pct", "2024-12-31", 12.0)], tmp)
    b = Stub("b", [("B_UNEMP_FR", "FR", "HH", "unemployment", "pct", "2026-11-30", 7.5)], tmp)
    c = Stub("c", [], tmp, fail=True)
    return [a, b, c]


def test_build_panel_combines_and_isolates_failures(tmp_path):
    df, errors = P.build_panel(_sources(tmp_path), write=False)
    assert set(df["source"]) == {"a", "b"} and len(df) == 4
    assert list(errors) == ["c"]


def test_coverage_counts_only_current_series(tmp_path):
    df, _ = P.build_panel(_sources(tmp_path), write=False)
    cov = P.coverage(df)
    assert cov.loc["FR", "corporate:burden"] == 1 and cov.loc["FR", "household:burden"] == 1
    assert cov.loc["FR", "household:stress"] == 1
    assert cov.loc["JP", "corporate:burden"] == 0  # 18 months older than the newest DSR
    assert cov.loc["FR", "household_groups"] == 2 and cov.loc["FR", "name"] == "France"


def test_coverage_markdown(tmp_path):
    df, errors = P.build_panel(_sources(tmp_path), write=False)
    out = P.write_coverage_md(P.coverage(df), df, errors, path=tmp_path / "cov.md")
    text = out.read_text()
    assert "| FR | France |" in text and "Sources that failed" in text
