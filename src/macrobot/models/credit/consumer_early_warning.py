"""Consumer early warning: which household and card-book indicators lead losses?

The loss satellites answer "what happens to delinquency *if* unemployment
rises". This model asks the complementary question: what is already visible
in households' own expectations and in banks' card books, and has it led card
charge-offs before?

Indicators (quarterly averages):

- **NY Fed Survey of Consumer Expectations** (2013+): expected probability of
  missing a debt payment, of losing one's job, of higher US unemployment; net
  share expecting credit to be harder to get; net share expecting to be worse
  off financially.
- **Large-bank card books** (Philadelphia Fed FR Y-14M aggregates, 2012+):
  30+ day delinquency, share of accounts paying only the minimum, 90th
  percentile utilization, 10th percentile credit score, share of line
  decreases, share of new accounts below 660.

For each indicator x and the target y (bank card charge-off rate), with Δ4 the
4-quarter change, the model reports for leads h = 0..`max_lead` quarters

    corr(Δ4 x_t, Δ4 y_{t+h})
    incremental R² of Δ4 x_t in   Δ4 y_{t+h} = a + b·Δ4 y_t + c·Δ4 x_t

and calls the indicator **leading** when, at its best lead h* ≥ 1, the
incremental R² is at least `min_incr_r2` and c has the expected sign. A leading
indicator's latest reading gives an implied Δ4 y at t+h*. Each indicator's
level is also expressed as a z-score against its own history, signed so that
positive means more stress; the composite is the mean signed z of the leading
indicators.

SCE delinquency, job-loss and income expectations are also reported by
respondent group (age, income, education, region): latest 3-month average,
z-score against the group's own history, and 12-month change.

Honest limits: the sample is about forty quarters with one loss upswing
(2022-24) outside the excluded pandemic quarters, so "has led before" means
"led in that one episode". Segment series rest on a few hundred respondents.

Reference: Armantier, Topa, van der Klaauw & Zafar (2017), "An overview of
the Survey of Consumer Expectations," FRBNY *Economic Policy Review* 23(2),
for the survey; the lead test is the standard marginal-predictive-content
regression of Stock & Watson (2003), "Forecasting output and inflation: the
role of asset prices," *Journal of Economic Literature* 41(3).

Reproduction target (offline): on a synthetic DGP where one indicator leads
the target by three quarters and another is noise, recover lead = 3, flag the
first as leading and not the second.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Armantier, Topa, van der Klaauw, Zafar",
    year=2017,
    title="An overview of the Survey of Consumer Expectations",
    link="https://www.newyorkfed.org/research/epr/2017/epr_2017_survey-consumer-expectations_armantier",
)
PANDEMIC = (date(2020, 4, 1), date(2021, 12, 31))


@dataclass(frozen=True)
class IndicatorSpec:
    key: str
    label: str
    source: str            # "sce:<id>" | "fred:<id>"
    sign: int              # +1: higher = more stress; −1: lower = more stress
    group: str             # "households" | "card books"
    unit: str = "%"


INDICATORS: tuple[IndicatorSpec, ...] = (
    IndicatorSpec("sce_delinq", "Expect to miss a debt payment", "sce:SCE_DELINQ_ALL", 1,
                  "households"),
    IndicatorSpec("sce_jobloss", "Expect to lose job", "sce:SCE_JOBLOSS_ALL", 1, "households"),
    IndicatorSpec("sce_unemp", "Expect higher US unemployment", "sce:SCE_UNEMP_ALL", 1,
                  "households"),
    IndicatorSpec("sce_credit", "Expect credit harder to get (net)",
                  "sce:SCE_CREDIT_HARDER_ALL", 1, "households"),
    IndicatorSpec("sce_fin", "Expect to be worse off (net)", "sce:SCE_FIN_WORSE_ALL", 1,
                  "households"),
    IndicatorSpec("card_dpd30", "Card balances 30+ days late", "fred:RCCCBBALDPD30P", 1,
                  "card books"),
    IndicatorSpec("card_minpay", "Accounts paying only the minimum", "fred:RCCCBSHRMIN", 1,
                  "card books"),
    IndicatorSpec("card_util90", "Utilization, 90th percentile",
                  "fred:RCCCBACTIVEUTILPCT90", 1, "card books"),
    IndicatorSpec("card_score10", "Credit score, 10th percentile", "fred:RCCCBSCOREPCT10",
                  -1, "card books", unit="pts"),
    IndicatorSpec("card_linecut", "Accounts with a line decrease", "fred:RCCCBPCTCLDEC", 1,
                  "card books"),
    IndicatorSpec("card_sub660", "New accounts below 660", "fred:RCCCOACTPCTSCORELT660", 1,
                  "card books"),
)
SEGMENT_TOPICS: dict[str, str] = {
    "DELINQ": "Expect to miss a debt payment",
    "JOBLOSS": "Expect to lose job",
    "HHINC": "Expected household income growth",
}
SEGMENTS: dict[str, str] = {
    "AGE_U40": "Under 40", "AGE_4060": "40-60", "AGE_O60": "Over 60",
    "INC_U50": "Income < $50k", "INC_50100": "$50-100k", "INC_O100": "> $100k",
    "EDU_HS": "High school", "EDU_SC": "Some college", "EDU_BA": "BA+",
    "REG_W": "West", "REG_MW": "Midwest", "REG_S": "South", "REG_NE": "Northeast",
}


@dataclass(frozen=True)
class EarlyWarningConfig(ModelConfig):
    indicators: tuple[IndicatorSpec, ...] = INDICATORS
    target: str = "CORCCACBS"              # bank card net charge-off rate
    target_label: str = "Card charge-off rate"
    sample_start: date = date(2012, 1, 1)
    exclude: tuple[date, date] | None = PANDEMIC
    max_lead: int = 8
    min_incr_r2: float = 0.10
    min_obs: int = 24
    history_quarters: int = 32
    segment_window_months: int = 3


@dataclass
class IndicatorFit:
    level: float
    z: float                    # signed: + = more stress
    chg4q: float
    lead: int
    corr: float
    incr_r2: float
    coef: float
    n: int
    leading: bool
    implied: float              # implied Δ4 target at t + lead (nan unless leading)
    history: pd.Series


class ConsumerEarlyWarningModel(MacroModel):
    """Lead-lag screen of household-expectation and card-book indicators
    against the card charge-off rate, plus expectations by respondent group."""

    model_id = "consumer_early_warning"
    paper = PAPER
    config: EarlyWarningConfig

    def __init__(self, config: EarlyWarningConfig | None = None) -> None:
        self.config: EarlyWarningConfig = config or EarlyWarningConfig()
        self.fits: dict[str, IndicatorFit] = {}
        self.segments: dict[str, dict[str, float]] = {}
        self.target_level = float("nan")
        self.target_chg4q = float("nan")
        self.vintage: pd.Timestamp | None = None

    def required_series(self) -> list[str]:
        return [self.config.target] + [i.source.split(":", 1)[1]
                                       for i in self.config.indicators]

    @classmethod
    def from_fred(cls, config: EarlyWarningConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> ConsumerEarlyWarningModel:
        from macrobot.data.fred import FredSource
        from macrobot.data.nyfed_sce import NYFedSCESource

        cfg = config or EarlyWarningConfig()
        fred, sce = FredSource(), NYFedSCESource()
        fetch: dict[str, date] = {"start": cfg.sample_start}
        if end is not None:
            fetch["end"] = end
        cols = {"target": fred.get_series(cfg.target, **fetch).values.astype(float)
                .resample("QE").mean()}
        for ind in cfg.indicators:
            provider, sid = ind.source.split(":", 1)
            src = sce if provider == "sce" else fred
            cols[ind.key] = src.get_series(sid, **fetch).values.astype(float) \
                .resample("QE").mean()
        model = cls(cfg).fit(Panel(frame=pd.DataFrame(cols), source="fred+nyfed_sce"))
        monthly = sce.frame()
        if end is not None:
            monthly = monthly[monthly.index <= pd.Timestamp(end)]
        model.fit_segments(monthly)
        return model

    def _lead_test(self, x: pd.Series, y: pd.Series, h: int) -> tuple[float, float, float, int]:
        """(corr, incremental R², coefficient on x, n) for Δ4 y_{t+h} on Δ4 y_t, Δ4 x_t."""
        df = pd.concat([x.diff(4).rename("x"), y.diff(4).rename("y0"),
                        y.diff(4).shift(-h).rename("y")], axis=1, sort=True).dropna()
        if self.config.exclude is not None and isinstance(df.index, pd.DatetimeIndex):
            lo, hi = (pd.Timestamp(d) for d in self.config.exclude)
            df = df[(df.index < lo) | (df.index > hi)]
        n = len(df)
        if n < self.config.min_obs or df["y"].var() == 0 or df["x"].var() == 0:
            return float("nan"), float("nan"), float("nan"), n
        base = np.column_stack([np.ones(n), df["y0"]])
        full = np.column_stack([base, df["x"]])
        yv = df["y"].to_numpy(float)
        r0 = yv - base @ np.linalg.lstsq(base, yv, rcond=None)[0]
        b = np.linalg.lstsq(full, yv, rcond=None)[0]
        r1 = yv - full @ b
        return (float(df["x"].corr(df["y"])), float((r0.var() - r1.var()) / yv.var()),
                float(b[2]), n)

    def fit(self, data: Panel) -> ConsumerEarlyWarningModel:
        df, cfg = data.frame, self.config
        y = df["target"].dropna()
        self.target_level = float(y.iloc[-1])
        self.target_chg4q = float(y.diff(4).dropna().iloc[-1]) if len(y) > 4 else float("nan")
        self.vintage = y.index[-1] if isinstance(y.index, pd.DatetimeIndex) else None
        self.fits = {}
        for ind in cfg.indicators:
            if ind.key not in df.columns:
                continue
            x = df[ind.key].dropna()
            if len(x) < cfg.min_obs:
                continue
            tests = {h: self._lead_test(x, df["target"], h) for h in range(cfg.max_lead + 1)}
            ahead = {h: t for h, t in tests.items() if h >= 1 and np.isfinite(t[1])}
            if not ahead:
                continue
            lead = max(ahead, key=lambda h: ahead[h][1])
            corr, incr, coef, n = ahead[lead]
            leading = bool(incr >= cfg.min_incr_r2 and coef * ind.sign > 0)
            sd = float(x.std())
            chg = float(x.diff(4).dropna().iloc[-1])
            implied = float("nan")
            if leading:
                d = pd.concat([x.diff(4).rename("x"), df["target"].diff(4).rename("y0"),
                               df["target"].diff(4).shift(-lead).rename("y")],
                              axis=1, sort=True)
                fit_rows = d.dropna()
                if cfg.exclude is not None and isinstance(fit_rows.index, pd.DatetimeIndex):
                    lo, hi = (pd.Timestamp(v) for v in cfg.exclude)
                    fit_rows = fit_rows[(fit_rows.index < lo) | (fit_rows.index > hi)]
                A = np.column_stack([np.ones(len(fit_rows)), fit_rows["y0"], fit_rows["x"]])
                b = np.linalg.lstsq(A, fit_rows["y"].to_numpy(float), rcond=None)[0]
                last = d[["x", "y0"]].dropna().iloc[-1]
                implied = float(b[0] + b[1] * last["y0"] + b[2] * last["x"])
            self.fits[ind.key] = IndicatorFit(
                level=float(x.iloc[-1]),
                z=float(ind.sign * (x.iloc[-1] - x.mean()) / sd) if sd > 0 else 0.0,
                chg4q=chg, lead=lead, corr=corr, incr_r2=incr, coef=coef, n=n,
                leading=leading, implied=implied,
                history=x.tail(cfg.history_quarters))
            if isinstance(x.index, pd.DatetimeIndex) and (self.vintage is None
                                                          or x.index[-1] > self.vintage):
                self.vintage = x.index[-1]
        return self

    def fit_segments(self, monthly: pd.DataFrame) -> ConsumerEarlyWarningModel:
        """Latest reading, own-history z and 12-month change per respondent group."""
        w = self.config.segment_window_months
        self.segments = {}
        for topic in SEGMENT_TOPICS:
            for seg in ("ALL", *SEGMENTS):
                sid = f"SCE_{topic}_{seg}"
                if sid not in monthly.columns:
                    continue
                s = monthly[sid].dropna().rolling(w).mean().dropna()
                if len(s) < 24:
                    continue
                sd = float(s.std())
                self.segments[f"{topic}_{seg}"] = {
                    "level": float(s.iloc[-1]),
                    "z": float((s.iloc[-1] - s.mean()) / sd) if sd > 0 else 0.0,
                    "chg12": float(s.iloc[-1] - s.iloc[-13]) if len(s) > 13 else float("nan"),
                }
        return self

    @property
    def composite_z(self) -> float:
        zs = [f.z for f in self.fits.values() if f.leading]
        return float(np.mean(zs)) if zs else float("nan")

    def forecast(self, horizon: int = 12) -> Forecast:
        """`ew_<key>_{level,z,chg4q,lead,corr,incr_r2,coef,n,leading,implied}`,
        `ew_<key>_hist` at horizon −k (k quarters ago), `ew_composite_z`,
        `ew_implied_median`, `ew_target_{level,chg4q}`, and
        `ew_seg_<TOPIC>_<SEG>_{level,z,chg12}`."""
        if not self.fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        rows: list[dict] = []

        def add(var: str, v: float, h: int = 0) -> None:
            rows.append({"variable": var, "horizon": h, "point": v,
                         "lower": np.nan, "upper": np.nan})

        for key, f in self.fits.items():
            for name in ("level", "z", "chg4q", "corr", "incr_r2", "coef", "implied"):
                add(f"ew_{key}_{name}", getattr(f, name))
            add(f"ew_{key}_lead", float(f.lead))
            add(f"ew_{key}_n", float(f.n))
            add(f"ew_{key}_leading", 1.0 if f.leading else 0.0)
            for k, v in enumerate(reversed(f.history.to_list())):
                add(f"ew_{key}_hist", float(v), -k)
        implied = [f.implied for f in self.fits.values() if f.leading and np.isfinite(f.implied)]
        add("ew_composite_z", self.composite_z)
        add("ew_implied_median", float(np.median(implied)) if implied else float("nan"))
        add("ew_target_level", self.target_level)
        add("ew_target_chg4q", self.target_chg4q)
        for key, d in self.segments.items():
            for name, v in d.items():
                add(f"ew_seg_{key}_{name}", v)
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=None if self.vintage is None else self.vintage.date())

    def reproduce(self) -> ReproReport:
        """A 3-quarter leader is found at lead 3 and flagged; noise is not."""
        rng = np.random.default_rng(self.config.seed)
        n = 400
        x = pd.Series(np.cumsum(rng.normal(0, 1, n)))
        noise = pd.Series(np.cumsum(rng.normal(0, 1, n)))
        y = 0.5 * x.shift(3).fillna(0.0) + pd.Series(np.cumsum(rng.normal(0, 0.15, n)))
        cfg = EarlyWarningConfig(
            indicators=(IndicatorSpec("lead", "Leader", "sce:X", 1, "t"),
                        IndicatorSpec("noise", "Noise", "sce:Z", 1, "t")),
            exclude=None, seed=self.config.seed)
        m = ConsumerEarlyWarningModel(cfg).fit(
            Panel(frame=pd.DataFrame({"target": y, "lead": x, "noise": noise}),
                  source="synthetic"))
        ok = (m.fits["lead"].lead == 3 and m.fits["lead"].leading
              and not m.fits["noise"].leading)
        return ReproReport(target="lead recovery (3 quarters) and noise rejection",
                           achieved=float(abs(m.fits["lead"].lead - 3) + (0 if ok else 1)),
                           expected=0.0, tolerance=0.5)
