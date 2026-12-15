"""Corporate filings distress index — management's own words, from SEC EDGAR.

Earnings-call transcripts aren't free; SEC filings are, and they carry the same
signal in harder language. Quarterly since 2001, from EDGAR full-text search:

- **going concern**  — share of 10-K/10-Q filings with "going concern" language
  (auditor/management doubt about survival; the 10-K/10-Q analogue of a
  stressed earnings call)
- **forbearance**    — share of 8-Ks mentioning a "forbearance agreement"
  (lenders standing still on a covenant/payment default)
- **RSA**            — share of 8-Ks announcing a "restructuring support agreement"
  (pre-packaged bankruptcy, weeks from filing)
- **chapter 11**     — share of 8-Ks with "voluntary petition" (bankruptcy filed)

Each share = phrase hits / all filings of those forms (weekly-summed
denominators), log-transformed and z-scored over history; the composite is the
mean z. Forbearance / RSA lead realized defaults (lenders and sponsors see
trouble first); chapter-11 filings are the defaults themselves.

Reference: Beaver (1966) and Altman (1968) established that public-filing
disclosures carry default information; Mayew, Sethuraman & Venkatachalam (2015,
*The Accounting Review*) show MD&A going-concern language predicts bankruptcy
beyond accounting ratios. This module is an aggregate, time-series analogue.

Status: **experimental**. Validation (`scripts/validate_filings_distress.py`,
quarterly 2001-2026, corr with next-4q Δ C&I charge-offs / NBER AUC):
going-concern Δ4q +0.50 (the one strong lead; feeds `default_cycle_filings`);
forbearance level AUC 0.74; RSA −0.20 / 0.38 and Chapter-11 +0.15 / 0.38 —
the "voluntary petition" phrase is largely boilerplate; composite AUC 0.53
(no signal). Shares are seasonal (Q1 10-K season lowers the going-concern
share), so use 4q changes, not levels.
Reproduction target (offline): composite rises when every share rises.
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
    "rsa": ('"restructuring support agreement"', CURRENT, CURRENT),
    "chapter11": ('"voluntary petition"', CURRENT, CURRENT),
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
        out["composite_z"] = z.mean(axis=1)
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
        """Latest-quarter readings (h=0) + 4q change of the composite."""
        idx = self._require_index()
        last = idx.iloc[-1]
        rows = [{"variable": f"fd_{col}", "horizon": 0, "point": float(last[col]),
                 "lower": np.nan, "upper": np.nan}
                for col in idx.columns if np.isfinite(last[col])]
        if len(idx) > 4:
            rows.append({"variable": "fd_composite_z_chg4q", "horizon": 0,
                         "point": float(last["composite_z"] - idx["composite_z"].iloc[-5]),
                         "lower": np.nan, "upper": np.nan})
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=idx.index[-1].date())

    def reproduce(self) -> ReproReport:
        """Composite must rise in a quarter where every component share doubles."""
        idx = pd.date_range("2010-03-31", periods=40, freq="QE")
        rng = np.random.default_rng(self.config.seed)
        base = {c: 0.01 * np.exp(rng.normal(0, 0.1, 40)) for c in COMPONENTS}
        frame = pd.DataFrame(base, index=idx)
        frame.iloc[-1] *= 2.0
        self.fit(Panel(frame=frame, source="synthetic"))
        comp = self._require_index()["composite_z"]
        ok = comp.iloc[-1] > comp.iloc[:-1].max()
        return ReproReport(target="composite peaks when all shares double",
                           achieved=1.0 if ok else 0.0, expected=1.0, tolerance=0.0)
