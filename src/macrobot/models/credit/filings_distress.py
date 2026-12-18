"""Corporate filings distress signals: management's own words, from SEC EDGAR.

Earnings-call transcripts aren't free; SEC filings are, and they carry the same
signal in harder language. Quarterly since 2001, from EDGAR full-text search:

- **going concern**: share of 10-K/10-Q filings with "going concern" language
  (auditor or management doubt about survival).
- **forbearance**: share of 8-Ks mentioning a "forbearance agreement" (lenders
  standing still on a covenant or payment default).

Each share = phrase hits / all filings of those forms (weekly-summed
denominators), log-transformed and z-scored over history. Shares are seasonal
(the Q1 10-K season lowers the going-concern share), so the going-concern
signal is its 4-quarter change.

Reference: Mayew, Sethuraman & Venkatachalam (2015, *The Accounting Review*)
show going-concern language in MD&A predicts bankruptcy beyond accounting
ratios. This module is an aggregate, time-series analogue.

**Reproduction (2026-12-18).** Stylized fact: going-concern disclosures lead
credit losses. On the cached fixture (`tests/fixtures/edgar_distress_shares_
2001_2026.csv`, 2001-2026) the 4q change in the going-concern z correlates
+0.50 with the next 4 quarters' change in the C&I charge-off rate
(`lead_statistics`; test tolerance ±0.15), and the forbearance level has
recession AUC 0.74. The going-concern change feeds `default_cycle_filings`.

**Retired 2026-12-18:** the restructuring-support-agreement and Chapter 11
("voluntary petition") shares and the four-way composite. Validation found no
signal (RSA lead corr −0.20, AUC 0.38; Chapter 11 +0.15, AUC 0.38, the phrase
is largely boilerplate; composite AUC 0.53).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Mayew, Sethuraman, Venkatachalam",
    year=2015,
    title="MD&A Disclosure and the Firm's Ability to Continue as a Going Concern",
    link="https://doi.org/10.2308/accr-51018",
)

PERIODIC = "10-K,10-Q"
CURRENT = "8-K"
# component → (phrase, forms, denominator forms)
COMPONENTS: dict[str, tuple[str, str, str]] = {
    "going_concern": ('"going concern"', PERIODIC, PERIODIC),
    "forbearance": ('"forbearance agreement"', CURRENT, CURRENT),
}
# Near-universal terms used as the all-filings denominator per form set.
DENOMINATOR_QUERY: dict[str, str] = {PERIODIC: '"financial statements"', CURRENT: "item"}


@dataclass(frozen=True)
class FilingsDistressConfig(ModelConfig):
    components: tuple[str, ...] = tuple(COMPONENTS)
    start: date = date(2001, 1, 1)


class FilingsDistressModel(MacroModel):
    """EDGAR phrase shares → per-component and composite distress z-scores."""

    model_id = "filings_distress"
    paper = PAPER
    config: FilingsDistressConfig

    def __init__(self, config: FilingsDistressConfig | None = None) -> None:
        self.config: FilingsDistressConfig = config or FilingsDistressConfig()
        self.index: pd.DataFrame | None = None

    def required_series(self) -> list[str]:
        return [f"{COMPONENTS[c][0]}|{COMPONENTS[c][1]}" for c in self.config.components]

    @classmethod
    def from_fred(cls, config: FilingsDistressConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> FilingsDistressModel:
        """Live builder (pipeline name): EDGAR full-text counts → shares → fit.
        The in-progress quarter is dropped (partial denominators)."""
        from macrobot.data.edgar_fts import EdgarFullTextSource

        cfg = config or FilingsDistressConfig()
        src = EdgarFullTextSource()
        denoms = {forms: src.quarterly_counts(q, forms, cfg.start, end, weekly=True)
                  for forms, q in DENOMINATOR_QUERY.items()}
        cols = {}
        for c in cfg.components:
            phrase, forms, den = COMPONENTS[c]
            hits = src.quarterly_counts(phrase, forms, cfg.start, end)
            cols[c] = hits / denoms[den].reindex(hits.index)
        frame = pd.DataFrame(cols)
        today = pd.Timestamp(end or date.today())
        frame = frame[frame.index < today + pd.offsets.QuarterEnd(0)]   # drop partial qtr
        return cls(cfg).fit(Panel(frame=frame, source="edgar_fts"))

    def fit(self, data: Panel) -> FilingsDistressModel:
        """`data.frame`: quarterly shares (0..1) per component."""
        df = data.frame.sort_index().astype(float)
        z = pd.DataFrame(index=df.index)
        for c in df.columns:
            x = np.log(df[c].clip(lower=1e-6))
            z[f"{c}_z"] = (x - x.mean()) / x.std()
        out = df.add_suffix("_share").join(z)
        if "going_concern_z" in out:
            out["going_concern_z_chg4q"] = out["going_concern_z"].diff(4)
        self.index = out
        return self

    def _require_index(self) -> pd.DataFrame:
        if self.index is None or self.index.empty:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        return self.index

    def quarterly(self) -> pd.DataFrame:
        return self._require_index()

    def artifacts(self) -> dict[str, pd.DataFrame]:
        """Index history for reporting (written by the update pipeline)."""
        return {"filings_distress_index": self._require_index()}

    def forecast(self, horizon: int = 12) -> Forecast:
        """Latest-quarter readings (h=0): shares, z-scores, going-concern Δ4q."""
        idx = self._require_index()
        last = idx.iloc[-1]
        rows = [{"variable": f"fd_{col}", "horizon": 0, "point": float(last[col]),
                 "lower": np.nan, "upper": np.nan}
                for col in idx.columns if np.isfinite(last[col])]
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=idx.index[-1].date())

    def reproduce(self) -> ReproReport:
        """Offline mechanics check: the going-concern Δ4q picks up a jump in the
        share (the real-data lead is tested on the cached EDGAR fixture)."""
        idx = pd.date_range("2010-03-31", periods=40, freq="QE")
        rng = np.random.default_rng(self.config.seed)
        frame = pd.DataFrame({c: 0.01 * np.exp(rng.normal(0, 0.1, 40)) for c in COMPONENTS},
                             index=idx)
        frame.iloc[-1] *= 2.0
        self.fit(Panel(frame=frame, source="synthetic"))
        chg = self._require_index()["going_concern_z_chg4q"]
        ok = chg.iloc[-1] > chg.iloc[:-1].max()
        return ReproReport(target="going-concern Δ4q peaks when the share doubles",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.0)


def lead_statistics(index: pd.DataFrame, charge_offs: pd.Series,
                    recession: pd.Series) -> pd.DataFrame:
    """Per z-score column: correlation of its level and 4q change with the next
    4 quarters' change in `charge_offs`, and its recession AUC (quarterly)."""
    from macrobot.estimation import roc_auc

    fwd = charge_offs.shift(-4) - charge_offs
    rows = []
    for col in [c for c in index.columns if c.endswith("_z")]:
        x = index[col]
        d = pd.DataFrame({"x": x, "dx": x.diff(4), "fwd": fwd, "rec": recession}).dropna()
        rows.append({"series": col, "corr_level_fwd4q_dCO": d["x"].corr(d["fwd"]),
                     "corr_d4q_fwd4q_dCO": d["dx"].corr(d["fwd"]),
                     "recession_auc": roc_auc(d["rec"].to_numpy(int), d["x"].to_numpy(float)),
                     "n": len(d)})
    return pd.DataFrame(rows)
