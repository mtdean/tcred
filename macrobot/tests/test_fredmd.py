"""FRED-MD / FRED-QD vintage source: parsing, as-known-at file choice, tcodes,
outliers, download failure, and the FRED-QD diffusion-index DFM. All files are
synthetic and written to tmp dirs; nothing touches the network."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrobot.data.fredmd import (
    FredMdSource,
    FredMdUnavailable,
    parse_fredmd_csv,
    remove_outliers,
)
from macrobot.models.nowcasting.dfm import DynamicFactorModel


def _write(path: Path, frame: pd.DataFrame, tcodes: dict[str, int], *, qd: bool) -> None:
    lines = ["sasdate," + ",".join(frame.columns)]
    if qd:
        lines.append("factors," + ",".join("1" for _ in frame.columns))
        lines.append("transform," + ",".join(str(tcodes[c]) for c in frame.columns))
    else:
        lines.append("Transform:," + ",".join(str(tcodes[c]) for c in frame.columns))
    for ts, row in frame.iterrows():
        cells = ["" if pd.isna(v) else f"{v:.6f}" for v in row]
        lines.append(f"{ts.month}/1/{ts.year}," + ",".join(cells))
    lines.append("," * len(frame.columns))          # blank trailing row, as in real files
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def _md_frame(n: int = 36, bump: float = 0.0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="MS")
    return pd.DataFrame({"INDPRO": 100.0 * np.exp(0.002 * np.arange(n)) + bump,
                         "UNRATE": 4.0 + 0.01 * np.arange(n)}, index=idx)


@pytest.fixture
def md_dir(tmp_path: Path) -> Path:
    d = tmp_path / "monthly"
    _write(d / "2020-02.csv", _md_frame(25), {"INDPRO": 5, "UNRATE": 2}, qd=False)
    # A later vintage revises the level of INDPRO and adds a month.
    _write(d / "2020-03.csv", _md_frame(26, bump=1.0), {"INDPRO": 5, "UNRATE": 2}, qd=False)
    return d


def test_parse_md_and_qd_layouts(md_dir: Path, tmp_path: Path):
    frame, tcodes = parse_fredmd_csv(md_dir / "2020-02.csv")
    assert tcodes == {"INDPRO": 5, "UNRATE": 2}
    assert len(frame) == 25 and frame.index[0] == pd.Timestamp("2018-01-01")
    _write(tmp_path / "qd.csv", _md_frame(8), {"INDPRO": 5, "UNRATE": 2}, qd=True)
    qframe, qcodes = parse_fredmd_csv(tmp_path / "qd.csv")
    assert qcodes == {"INDPRO": 5, "UNRATE": 2} and len(qframe) == 8


def test_vintage_is_known_only_from_month_end(md_dir: Path):
    src = FredMdSource(directory=md_dir)
    assert src.vintages() == [date(2020, 2, 1), date(2020, 3, 1)]
    assert src.vintage_for(date(2020, 3, 15)) == date(2020, 2, 1)
    assert src.vintage_for(date(2020, 3, 31)) == date(2020, 3, 1)
    with pytest.raises(FredMdUnavailable):
        src.vintage_for(date(2020, 2, 28))


def test_panel_replays_revisions(md_dir: Path):
    src = FredMdSource(directory=md_dir)
    early = src.get_panel(["INDPRO"], vintage=date(2020, 3, 1))
    late = src.get_panel(["INDPRO"], vintage=date(2020, 4, 1))
    assert early.vintage == date(2020, 2, 1) and late.vintage == date(2020, 3, 1)
    assert len(late.frame) == len(early.frame) + 1
    assert late.frame["INDPRO"].iloc[0] == pytest.approx(early.frame["INDPRO"].iloc[0] + 1.0)
    assert src.get_panel().vintage == date(2020, 3, 1)       # newest by default
    s = src.get_series("UNRATE", start=date(2019, 1, 1), vintage=date(2020, 3, 31))
    assert s.values.index.min() == pd.Timestamp("2019-01-01") and s.vintage == date(2020, 3, 1)


def test_transform_applies_tcodes(md_dir: Path):
    p = FredMdSource(directory=md_dir).get_panel(["INDPRO", "UNRATE"], transform=True)
    assert p.meta["tcodes"] == {"INDPRO": 5, "UNRATE": 2}
    assert p.frame["UNRATE"].dropna().round(6).eq(0.01).all()
    assert p.frame["INDPRO"].iloc[1:].notna().all()


def test_outlier_rule_masks_extreme_points():
    x = pd.DataFrame({"a": np.r_[np.linspace(-1, 1, 50), 100.0]})
    assert remove_outliers(x)["a"].isna().sum() == 1


def test_missing_files_and_current_fallback(tmp_path: Path):
    src = FredMdSource(directory=tmp_path / "none")
    with pytest.raises(FredMdUnavailable, match="fetch_fredmd"):
        src.get_panel()
    _write(tmp_path / "cur" / "current.csv", _md_frame(5), {"INDPRO": 5, "UNRATE": 2}, qd=False)
    p = FredMdSource(directory=tmp_path / "cur").get_panel(["INDPRO"])
    assert p.vintage is None and p.meta["file"] == "current.csv"
    with pytest.raises(KeyError):
        FredMdSource(directory=tmp_path / "cur").get_panel(["NOPE"])


def test_download_failure_names_the_manual_path(tmp_path: Path, monkeypatch):
    import requests

    def boom(*a, **k):
        raise requests.ConnectionError("stalled")

    monkeypatch.setattr(requests, "get", boom)
    with pytest.raises(FredMdUnavailable, match=r"2025-01\.csv"):
        FredMdSource("quarterly", directory=tmp_path).download_vintage("2025-01")


def _qd_frame(seed: int = 3, n: int = 120, n_series: int = 30) -> pd.DataFrame:
    """Log-levels driven by two persistent factors; GDPC1 loads on both."""
    rng = np.random.default_rng(seed)
    f = np.zeros((n, 2))
    for t in range(1, n):
        f[t] = np.array([0.8, 0.6]) * f[t - 1] + rng.normal(scale=0.5, size=2)
    cols = {}
    for i in range(n_series):
        growth = 0.005 + 0.004 * (f @ rng.normal(size=2)) + rng.normal(scale=0.002, size=n)
        cols[f"S{i}"] = 100 * np.exp(np.cumsum(growth))
    cols["GDPC1"] = 100 * np.exp(np.cumsum(0.006 + 0.004 * f.sum(axis=1)
                                           + rng.normal(scale=0.001, size=n)))
    frame = pd.DataFrame(cols, index=pd.date_range("1990-03-01", periods=n, freq="3MS"))
    frame.loc[: frame.index[40], "S0"] = np.nan       # late starter: must be dropped
    frame.loc[frame.index[-1], "S1"] = np.nan         # ragged edge: must be dropped
    return frame


def test_dfm_from_fredqd(tmp_path: Path):
    d = tmp_path / "quarterly"
    frame = _qd_frame()
    _write(d / "2020-01.csv", frame, {c: 5 for c in frame.columns}, qd=True)
    src = FredMdSource("quarterly", directory=d)
    m = DynamicFactorModel.from_fredqd(start=date(1990, 1, 1), vintage=date(2020, 1, 31),
                                       source=src)
    names = m.factor_loadings().index
    assert "S0" not in names and "S1" not in names and "GDPC1" in names
    assert len(names) == frame.shape[1] - 2
    assert m._fit is not None and m._fit.bridge_r2 > 0.5
    fc = m.forecast(2)
    assert fc.vintage == date(2020, 1, 1)
    assert {"GDPC1_now", "GDPC1_h1", "GDPC1_h2"} <= set(fc.frame["variable"])
