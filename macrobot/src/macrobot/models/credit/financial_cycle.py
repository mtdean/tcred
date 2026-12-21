"""The medium-term financial cycle: Drehmann, Borio & Tsatsaronis (2012), by band-pass filter and
turning points.

Status: **experimental**. Paper: BIS WP 380 (note: knowledge/papers/
drehmann-borio-tsatsaronis-2012.md). "We identify the financial cycle with the medium-term
component in the joint fluctuations of credit and property prices; equity prices do not fit this
picture well." (abstract); "Over the whole sample, the duration of the financial cycle is, on
average, around 16 years (64 quarters)." (p. 18).

Data (international panel, data/intl/panel.py), quarterly, per country:
    real credit        BIS credit to the private non-financial sector (domestic currency), deflated
                       by the CPI implied by BIS property prices (nominal index / real index)
    credit / GDP       BIS credit to the private non-financial sector, % of GDP
    real house prices  BIS residential property prices, real index
Each series is put in logs (credit / GDP kept in percentage points, as in the paper), passed
through the Christiano-Fitzgerald band-pass filter for the medium-term band of 32-120 quarters
(8-30 years; the asymmetric version, so the latest quarters are estimated with end-point
uncertainty), standardised within the country, and averaged into the financial cycle (at least two
of the three components required).

Turning points: a simplified Harding-Pagan rule on the composite. A peak (trough) is the maximum
(minimum) within ±`window` quarters (9 in the paper's medium-term setting); peaks and troughs
alternate; phases last at least `min_phase` quarters and full cycles at least `min_cycle` (40).

Outputs: the cycle per country × quarter, its turning points, the current phase (expansion since
the last trough, or contraction since the last peak) with quarters elapsed, and a check against
crisis dates: the share of non-COVID systemic banking crisis starts (data/intl/crises.py) within
±`crisis_window` quarters of a financial-cycle peak. The paper finds all 10 domestic crises in its
7-country sample at or near a peak. Result 2026-12-20: 36 countries; 24 of 40 crisis starts (60 %)
near a peak — our set adds imported 2008 euro-area crises and emerging markets; Sweden's 1990 peak
is not dated. Caveats: needs long histories (countries under `min_obs` quarters are skipped); the
last few years are revised as data arrive; the 2020-21 peaks partly reflect the COVID drop in GDP.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport


@dataclass(frozen=True)
class FinancialCycleConfig(ModelConfig):
    low: int = 32
    high: int = 120
    window: int = 9
    min_phase: int = 2
    min_cycle: int = 40
    min_obs: int = 80
    crisis_window: int = 12


def _series(wide: pd.DataFrame, cat: pd.DataFrame, cc: str) -> dict[str, pd.Series]:
    def pick(concept: str, sector: str | None, stem: str) -> pd.Series | None:
        m = (cat["country"] == cc) & (cat["concept"] == concept) & (cat["source"] == "bis")
        if sector is not None:
            m &= cat["sector"] == sector
        ids = [s for s in cat.index[m] if stem in s and s in wide]
        return wide[ids[0]].dropna() if ids else None

    out: dict[str, pd.Series] = {}
    cg = pick("credit_gdp", "PNFS", "BIS_CREDIT_GDP_PNFS")
    if cg is not None:
        out["credit_gdp"] = cg
    hr = pick("hpi_real", "HH", "BIS_HPI_REAL_")
    hn = pick("hpi_nominal", "HH", "BIS_HPI_NOMINAL_")
    if hr is not None:
        out["hpi_real"] = np.log(hr)
    lvl = pick("credit_level", "PNFS", "BIS_CREDIT_XDC_PNFS")
    if lvl is not None and hr is not None and hn is not None:
        cpi = (hn / hr).dropna()
        rc = (lvl / cpi.reindex(lvl.index)).dropna()
        if len(rc):
            out["real_credit"] = np.log(rc)
    return out


def bandpass(x: pd.Series, low: int, high: int) -> pd.Series:
    from statsmodels.tsa.filters.cf_filter import cffilter

    x = x.dropna()
    cyc, _ = cffilter(x.to_numpy(dtype=float), low=low, high=high, drift=True)
    return pd.Series(np.asarray(cyc).ravel(), index=x.index)


def turning_points(c: pd.Series, window: int, min_phase: int, min_cycle: int) -> pd.DataFrame:
    """Simplified Harding-Pagan: local extrema within ±window, alternating, min phase / cycle."""
    c = c.dropna()
    v = c.to_numpy()
    cand = []
    for i in range(window, len(v) - window):
        seg = v[i - window : i + window + 1]
        if v[i] == seg.max():
            cand.append((i, "peak"))
        elif v[i] == seg.min():
            cand.append((i, "trough"))
    tps: list[tuple[int, str]] = []
    for i, kind in cand:
        if tps and tps[-1][1] == kind:  # same type in a row: keep the more extreme
            j = tps[-1][0]
            if (kind == "peak" and v[i] > v[j]) or (kind == "trough" and v[i] < v[j]):
                tps[-1] = (i, kind)
            continue
        if tps and i - tps[-1][0] < min_phase:
            continue
        tps.append((i, kind))
    # enforce minimum full-cycle length (peak to peak, trough to trough)
    keep: list[tuple[int, str]] = []
    for i, kind in tps:
        same = [k for k in keep if k[1] == kind]
        if same and i - same[-1][0] < min_cycle:
            continue
        if keep and keep[-1][1] == kind:
            continue
        keep.append((i, kind))
    return pd.DataFrame(
        {
            "quarter": [c.index[i] for i, _ in keep],
            "type": [k for _, k in keep],
            "value": [v[i] for i, _ in keep],
        }
    )


class FinancialCycleModel(MacroModel):
    """Medium-term financial cycle per country (credit and house prices, band-pass filtered)."""

    model_id = "financial_cycle"
    paper = PaperRef(
        "Drehmann, Borio & Tsatsaronis",
        2012,
        "Characterising the financial cycle: don't lose sight of the medium term!",
        "https://www.bis.org/publ/work380.htm",
    )

    def __init__(self, config: FinancialCycleConfig | None = None) -> None:
        self.config: FinancialCycleConfig = config or FinancialCycleConfig()
        self.cycle: pd.DataFrame | None = None  # long: country, quarter, cycle, components
        self.tps: pd.DataFrame | None = None  # country, quarter, type, value

    def required_series(self) -> list[str]:
        return ["intl:bis"]

    @classmethod
    def from_fred(
        cls, config: FinancialCycleConfig | None = None, **_: object
    ) -> FinancialCycleModel:
        from macrobot.data.intl.panel import build_panel

        tidy, _errors = build_panel()
        return cls(config).fit_tidy(tidy)

    def fit(self, data: Panel) -> FinancialCycleModel:
        return self.fit_tidy(data.meta["tidy"])

    def fit_tidy(self, tidy: pd.DataFrame) -> FinancialCycleModel:
        from macrobot.models.credit.global_credit_cycle import to_quarterly

        cfg = self.config
        wide, cat = to_quarterly(tidy)
        rows, tps = [], []
        for cc in sorted(
            c
            for c in cat["country"].dropna().unique()
            if isinstance(c, str) and len(c) == 2 and c.isalpha() and c != "XM"
        ):
            comps = {}
            for name, s in _series(wide, cat, cc).items():
                s = (
                    s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="QE"))
                    .interpolate(limit=2)
                    .dropna()
                )
                if len(s) < cfg.min_obs:
                    continue
                f = bandpass(s, cfg.low, cfg.high)
                comps[name] = f / f.std()
            if len(comps) < 2:
                continue
            df = pd.DataFrame(comps)
            df["cycle"] = (
                df.mean(axis=1, skipna=False)
                if df.shape[1] == 3 and df.notna().all(axis=1).mean() > 0.8
                else df.mean(axis=1)
            )
            df["n_components"] = df[list(comps)].notna().sum(axis=1)
            df = df[df["n_components"] >= 2]
            if len(df) < cfg.min_obs:
                continue
            tp = turning_points(df["cycle"], cfg.window, cfg.min_phase, cfg.min_cycle)
            tp.insert(0, "country", cc)
            tps.append(tp)
            df.insert(0, "country", cc)
            rows.append(df.rename_axis("quarter").reset_index())
        self.cycle = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
        self.tps = (
            pd.concat(tps, ignore_index=True)
            if tps
            else pd.DataFrame(columns=["country", "quarter", "type", "value"])
        )
        return self

    # --- outputs -------------------------------------------------------------------------
    def current(self) -> pd.DataFrame:
        """Latest quarter per country: cycle value, phase since the last turning point, quarters
        elapsed, and the last peak / trough dates."""
        if self.cycle is None or self.tps is None:
            raise RuntimeError("fit first")
        out = []
        for cc, d in self.cycle.groupby("country"):
            last = d.iloc[-1]
            tp = self.tps[self.tps["country"] == cc]
            lp = tp[tp["type"] == "peak"]["quarter"].max()
            lt = tp[tp["type"] == "trough"]["quarter"].max()
            if pd.isna(lp) and pd.isna(lt):
                phase = "rising" if d["cycle"].diff(4).iloc[-1] > 0 else "falling"
                since = np.nan
            elif pd.isna(lp) or (not pd.isna(lt) and lt > lp):
                phase, since = "expansion", (last["quarter"].to_period("Q") - lt.to_period("Q")).n
            else:
                phase, since = "contraction", (last["quarter"].to_period("Q") - lp.to_period("Q")).n
            out.append(
                {
                    "country": cc,
                    "quarter": last["quarter"],
                    "cycle": float(last["cycle"]),
                    "change_4q": float(d["cycle"].diff(4).iloc[-1]),
                    "phase": phase,
                    "quarters_since_turn": since,
                    "last_peak": lp,
                    "last_trough": lt,
                    "n_components": int(last["n_components"]),
                }
            )
        return pd.DataFrame(out)

    def crisis_check(self, events: pd.DataFrame) -> dict:
        """Share of non-COVID crisis starts within ±crisis_window quarters of a cycle peak (for
        and dates covered by the cycle)."""
        if self.cycle is None or self.tps is None:
            raise RuntimeError("fit first")
        w = self.config.crisis_window
        hits, total, rows = 0, 0, []
        for _, e in events[~events["covid"]].iterrows():
            d = self.cycle[self.cycle["country"] == e["country"]]
            if d.empty:
                continue
            q = e["start"] + pd.offsets.QuarterEnd(0)
            if q < d["quarter"].min() + pd.offsets.QuarterEnd(w) or q > d[
                "quarter"
            ].max() - pd.offsets.QuarterEnd(w):
                continue
            peaks = self.tps[(self.tps["country"] == e["country"]) & (self.tps["type"] == "peak")]
            dist = [(q.to_period("Q") - p.to_period("Q")).n for p in peaks["quarter"]]
            near = [x for x in dist if abs(x) <= w]
            total += 1
            hits += bool(near)
            rows.append(
                {
                    "country": e["country"],
                    "start": e["start"].date(),
                    "quarters_after_peak": min(near, key=abs) if near else None,
                }
            )
        return {
            "crises": total,
            "near_peak": hits,
            "share": hits / total if total else float("nan"),
            "window_quarters": w,
            "detail": rows,
        }

    def forecast(self, horizon: int = 0) -> Forecast:
        """Nowcast: fincycle_<CC> = latest composite (SD units), fincycle_phase_<CC> 1 expansion /
        -1 contraction."""
        rows = []
        for _, r in self.current().iterrows():
            rows.append((f"fincycle_{r['country']}", 0, r["cycle"], np.nan, np.nan))
            rows.append(
                (
                    f"fincycle_phase_{r['country']}",
                    0,
                    1.0 if r["phase"] in ("expansion", "rising") else -1.0,
                    np.nan,
                    np.nan,
                )
            )
        return Forecast(
            model_id=self.model_id,
            frame=pd.DataFrame(rows, columns=["variable", "horizon", "point", "lower", "upper"]),
        )

    def artifacts(self) -> dict[str, pd.DataFrame]:
        if self.cycle is None or self.tps is None:
            return {}
        return {
            "financial_cycle_history": self.cycle.set_index("quarter"),
            "financial_cycle_turning_points": self.tps.set_index("country"),
            "financial_cycle_current": self.current().set_index("country"),
        }

    def reproduce(self) -> ReproReport:
        """Synthetic: a 64-quarter cycle plus noise yields peaks ~64 quarters apart (score =
        mean peak spacing, target 64 ± 12)."""
        q = pd.date_range("1960-03-31", periods=240, freq="QE")
        rng = np.random.default_rng(self.config.seed)
        base = np.sin(2 * np.pi * np.arange(240) / 64)
        tidy = []
        for sid, concept, sector, vals in (
            ("BIS_CREDIT_GDP_PNFS_ZZ", "credit_gdp", "PNFS", 100 + 20 * base),
            ("BIS_HPI_REAL_ZZ", "hpi_real", "HH", 100 * np.exp(0.3 * base)),
            ("BIS_HPI_NOMINAL_ZZ", "hpi_nominal", "HH", 100 * np.exp(0.3 * base)),
        ):
            tidy.append(
                pd.DataFrame(
                    {
                        "series_id": sid,
                        "country": "ZZ",
                        "sector": sector,
                        "concept": concept,
                        "unit": "x",
                        "period": q,
                        "value": vals * np.exp(rng.normal(0, 0.01, 240)),
                        "source": "bis",
                    }
                )
            )
        self.fit_tidy(pd.concat(tidy, ignore_index=True))
        assert self.tps is not None
        peaks = self.tps[self.tps["type"] == "peak"]["quarter"].sort_values()
        spacing = (
            float(
                np.mean(
                    [
                        (b.to_period("Q") - a.to_period("Q")).n
                        for a, b in zip(peaks[:-1], peaks[1:], strict=True)
                    ]
                )
            )
            if len(peaks) > 1
            else float("nan")
        )
        return ReproReport("synthetic 64-quarter cycle: mean peak spacing", spacing, 64.0, 12.0)
