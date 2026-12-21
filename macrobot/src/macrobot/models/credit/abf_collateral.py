"""ABF collateral stress: asset-class loss and collateral-value satellites.

`stress_satellites` answers "what does a macro shock do to corporate spreads and
bank C&I / card losses". An asset-based-finance book needs the same answer per
collateral type. This model fits one CLASS-style satellite per asset class —
4-quarter changes in a public performance series on 4-quarter changes in the
scenario variables — in two groups:

**Loss classes** (change in a loss / delinquency rate, pp):

    cards             Δ bank card charge-off rate          ~ Δu + SLOOS card
    personal loans    Δ new 90+ dq, "other" consumer (NY Fed) ~ Δu
    auto              Δ new 90+ dq, auto (NY Fed)           ~ Δu + %Δ used-car prices
    student           Δ new 90+ dq, student (NY Fed)        ~ Δu
    resi mortgage     Δ bank 1-4 family charge-off rate     ~ Δu + %Δ home prices
    CRE               Δ bank CRE charge-off rate            ~ Δu
    corporate loans   Δ bank C&I charge-off rate            ~ Δu + SLOOS C&I
    equipment leases  Δ bank lease charge-off rate          ~ Δu + SLOOS C&I

**Collateral-value / cash-flow drivers** (4-quarter % change):

    home prices (Case-Shiller)      ~ Δu
    used-car prices (CPI)           ~ Δu
    CRE prices (Fed Z.1 index)      ~ Δu
    oil (WTI)                       ~ Δu + ΔVIX       → PDP / royalty cash flow
    natural gas (Henry Hub)         ~ Δu              → PDP cash flow
    air traffic (US carrier RPMs)   ~ Δu              → aircraft lease demand

The driver equations let a scenario's unemployment move imply a collateral-price
move; the loss equations then use the *total* price move (implied + any extra
the user sets), the same "implied + overlay" pattern as rates vol and EBITDA.

Sample: quarterly 1990+ (NY Fed series 2003+), leaving out the pandemic
quarters as in `stress_satellites`. Student loans additionally drop 2020Q2
through 2025Q4: federal delinquencies were not reported during the payment
pause and on-ramp, and the 2025 catch-up is a reporting artefact.

An equation whose R² is below `min_r2` is marked not usable (`usable = 0`):
its sensitivities are reported but scenario engines apply no shock. On current
data that is student loans — delinquency there has followed policy, not the
labor market.

What this is not: bank and credit-bureau aggregates, not securitized-pool
performance; no structure (enhancement, triggers) — that is a separate layer.
Aircraft values and lease rates, data-center and royalty cash flows have no
public performance series and are not modelled here.

Reference: Hirtle, Kovner, Vickery & Bhanot (2016), "Assessing financial
stability: The Capital and Loss Assessment under Stress Scenarios (CLASS)
model," *Journal of Banking & Finance* 69: S35-S55 — net charge-off satellite
models by loan category on macro scenario variables.

Reproduction target (offline): recover known elasticities for every equation
on a synthetic change-regression DGP (max |b̂ − b| ≤ 0.05).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import Forecast, MacroModel, ModelConfig, PaperRef, ReproReport

PAPER = PaperRef(
    authors="Hirtle, Kovner, Vickery, Bhanot",
    year=2016,
    title="Assessing financial stability: The Capital and Loss Assessment under "
          "Stress Scenarios (CLASS) model",
    link="https://doi.org/10.1016/j.jbankfin.2015.09.021",
)

PANDEMIC = (date(2020, 4, 1), date(2021, 12, 31))
STUDENT_GAP = (date(2020, 4, 1), date(2025, 12, 31))


@dataclass(frozen=True)
class AssetClassSpec:
    """One satellite equation: `target` change on `regressors`."""

    key: str
    label: str
    kind: str                      # "loss" (pp change in a rate) | "driver" (% change)
    target: str                    # column of the fitted panel
    regressors: tuple[str, ...]
    measure: str                   # what the level series is, for display
    source: str                    # "fred:<id>" | "nyfed:<id>"
    exclude: tuple[date, date] | None = PANDEMIC
    relevance: str = ""            # which ABF exposures this informs


ASSET_CLASSES: tuple[AssetClassSpec, ...] = (
    AssetClassSpec("cards", "Credit cards", "loss", "d_cards", ("d_u", "sloos_card"),
                   "bank net charge-off rate", "fred:CORCCACBS",
                   relevance="card ABS, consumer revolving"),
    AssetClassSpec("personal", "Personal loans", "loss", "d_personal", ("d_u",),
                   "new 90+ day delinquency, other consumer", "nyfed:HHDC_NEW90_OTHER",
                   relevance="marketplace / consumer instalment"),
    AssetClassSpec("auto", "Auto loans", "loss", "d_auto", ("d_u", "p_car"),
                   "new 90+ day delinquency, auto", "nyfed:HHDC_NEW90_AUTO",
                   relevance="prime and subprime auto ABS"),
    AssetClassSpec("student", "Student loans", "loss", "d_student", ("d_u",),
                   "new 90+ day delinquency, student", "nyfed:HHDC_NEW90_STUDENT",
                   exclude=STUDENT_GAP, relevance="private and refi student loans"),
    AssetClassSpec("resi", "Residential mortgage", "loss", "d_resi", ("d_u", "p_hpi"),
                   "bank net charge-off rate, 1-4 family", "fred:CORSFRMACBS",
                   relevance="non-QM, RTL, HELOC / second lien"),
    AssetClassSpec("cre", "Commercial real estate", "loss", "d_cre", ("d_u",),
                   "bank net charge-off rate, CRE", "fred:CORCREXFACBS",
                   relevance="CRE CLO, SASB, data-center real estate (weak proxy)"),
    AssetClassSpec("corp_loans", "Corporate loans", "loss", "d_corp_loans",
                   ("d_u", "sloos_ci"), "bank net charge-off rate, C&I", "fred:CORBLACBS",
                   relevance="CLO collateral, middle-market loans, single names"),
    AssetClassSpec("leases", "Equipment leases", "loss", "d_leases", ("d_u", "sloos_ci"),
                   "bank net charge-off rate, leases", "fred:CORLFRACBS",
                   relevance="equipment ABS, small-ticket leasing"),
    AssetClassSpec("hpi", "Home prices", "driver", "p_hpi", ("d_u",),
                   "Case-Shiller national index", "fred:CSUSHPISA",
                   relevance="resi collateral value"),
    AssetClassSpec("car", "Used-car prices", "driver", "p_car", ("d_u",),
                   "CPI used cars and trucks", "fred:CUSR0000SETA02",
                   relevance="auto recovery values, lease residuals"),
    AssetClassSpec("cre_price", "CRE prices", "driver", "p_cre", ("d_u",),
                   "Fed Z.1 commercial real estate price index", "fred:BOGZ1FL075035503Q",
                   relevance="CRE collateral value"),
    AssetClassSpec("oil", "Oil (WTI)", "driver", "p_oil", ("d_u", "d_vix"),
                   "WTI spot", "fred:WTISPLC",
                   relevance="PDP and mineral-royalty cash flow (unhedged)"),
    AssetClassSpec("gas", "Natural gas", "driver", "p_gas", ("d_u",),
                   "Henry Hub spot", "fred:MHHNGSP",
                   relevance="PDP cash flow (unhedged)"),
    AssetClassSpec("air_traffic", "Air traffic", "driver", "p_air", ("d_u",),
                   "US carrier revenue passenger miles", "fred:AIRRPMTSID11",
                   relevance="aircraft lease demand and re-lease rates"),
)

# ABF exposures with no public performance series — named so the gap is visible.
NOT_MODELLED: tuple[tuple[str, str], ...] = (
    ("Aircraft values & lease rates",
     "appraiser data only; air traffic is the public demand proxy"),
    ("Data centers", "no public lease or default series; CRE is a weak proxy"),
    ("Royalties (music, pharma, IP)", "cash flows are asset-specific, not macro-driven"),
)


@dataclass(frozen=True)
class ABFCollateralConfig(ModelConfig):
    sample_start: date = date(1990, 1, 1)
    classes: tuple[AssetClassSpec, ...] = ASSET_CLASSES
    min_obs: int = 30
    # Below this R² an equation is reported but not used to shock anything.
    min_r2: float = 0.05
    not_modelled: tuple[tuple[str, str], ...] = field(default=NOT_MODELLED)
    # Loss-equation regressors with these prefixes are price levels: a positive
    # coefficient (prices fall → losses fall) is dropped and the equation refit.
    nonpositive_prefixes: tuple[str, ...] = ()
    # … and with these prefixes are unemployment: a negative coefficient
    # (unemployment rises → losses fall) is dropped the same way.
    nonnegative_prefixes: tuple[str, ...] = ()


@dataclass
class ClassFit:
    coefs: dict[str, float]
    tstats: dict[str, float]
    r2: float
    n: int
    level: float              # latest reading of the level series (nan if unknown)
    level_date: pd.Timestamp | None
    mean: float = float("nan")  # through-the-cycle average of the level series


class ABFCollateralModel(MacroModel):
    """OLS loss / collateral-value satellites by ABF asset class."""

    model_id = "abf_collateral"
    prefix = "abf"                 # stored variables are `<prefix>_<key>_…`
    paper = PAPER
    config: ABFCollateralConfig

    def __init__(self, config: ABFCollateralConfig | None = None) -> None:
        self.config: ABFCollateralConfig = config or ABFCollateralConfig()
        self.fits: dict[str, ClassFit] = {}
        self._levels: dict[str, tuple[float, pd.Timestamp]] = {}
        self._means: dict[str, float] = {}

    def required_series(self) -> list[str]:
        return (["UNRATE", "VIXCLS", "DRTSCLCC", "DRTSCILM"]
                + [c.source.split(":", 1)[1] for c in self.config.classes])

    @classmethod
    def from_fred(cls, config: ABFCollateralConfig | None = None, *,
                  start: date | None = None, end: date | None = None,
                  ) -> ABFCollateralModel:
        from macrobot.data.fred import FredSource
        from macrobot.data.nyfed_hhdc import NYFedHouseholdDebtSource

        cfg = config or ABFCollateralConfig()
        fred, hhdc = FredSource(), NYFedHouseholdDebtSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 1, 1, 1)}
        if end is not None:
            fetch["end"] = end

        def q(sid: str, how: str = "mean") -> pd.Series:
            s = fred.get_series(sid, **fetch).values.astype(float)
            return getattr(s.resample("QE"), how)()

        # Columns are collected first and framed once (inserting ~20+ columns one
        # by one fragments the frame); the index is the FRED drivers', as before.
        cols: dict[str, pd.Series] = {
            "d_u": q("UNRATE").diff(4), "d_vix": q("VIXCLS").diff(4),
            "sloos_card": q("DRTSCLCC"), "sloos_ci": q("DRTSCILM"),
        }
        base_index = pd.DataFrame(cols).index
        levels: dict[str, tuple[float, pd.Timestamp]] = {}
        means: dict[str, float] = {}
        for spec in cfg.classes:
            provider, sid = spec.source.split(":", 1)
            if provider == "nyfed":
                s = hhdc.get_series(sid, **fetch).values.astype(float)
                s.index = s.index + pd.offsets.QuarterEnd(0)
            else:
                s = q(sid, "last" if spec.kind == "loss" else "mean")
            cls._add_target(cols, spec, s, cfg, levels, means)
        frame = pd.DataFrame(cols).reindex(base_index)
        frame = frame[frame.index >= pd.Timestamp(cfg.sample_start)]
        model = cls(cfg)
        model._levels = levels
        model._means = means
        return model.fit(Panel(frame=frame, source="fred+nyfed"))

    @staticmethod
    def _add_target(cols: dict[str, pd.Series], spec: AssetClassSpec, s: pd.Series,
                    cfg: ABFCollateralConfig,
                    levels: dict[str, tuple[float, pd.Timestamp]],
                    means: dict[str, float], *, pct: bool | None = None) -> None:
        """Record a level series' latest reading and in-sample mean, and add its
        4-quarter change to `cols` (pp for losses, log-% for drivers; `pct`
        overrides the default for a driver that is itself a rate)."""
        s = s.dropna()
        if s.empty:
            return
        levels[spec.key] = (float(s.iloc[-1]), s.index[-1])
        in_sample = s[s.index >= pd.Timestamp(cfg.sample_start)]
        if spec.exclude is not None:
            lo, hi = (pd.Timestamp(d) for d in spec.exclude)
            in_sample = in_sample[(in_sample.index < lo) | (in_sample.index > hi)]
        means[spec.key] = float(in_sample.mean())
        as_pct = spec.kind == "driver" if pct is None else pct
        cols[spec.target] = np.log(s).diff(4) * 100.0 if as_pct else s.diff(4)

    def fit(self, data: Panel) -> ABFCollateralModel:
        df = data.frame
        self.fits = {}
        for spec in self.config.classes:
            cols = [spec.target, *spec.regressors]
            if any(c not in df.columns for c in cols):
                continue
            sub = df[cols]
            if spec.exclude is not None and isinstance(sub.index, pd.DatetimeIndex):
                lo, hi = (pd.Timestamp(d) for d in spec.exclude)
                sub = sub[(sub.index < lo) | (sub.index > hi)]
            sub = sub.dropna()
            if len(sub) < self.config.min_obs:
                continue
            y = sub[spec.target].to_numpy(float)
            regs = list(spec.regressors)
            while True:
                X = np.column_stack([np.ones(len(sub)), sub[regs].to_numpy(float)])
                b, *_ = np.linalg.lstsq(X, y, rcond=None)
                neg, pos = self.config.nonpositive_prefixes, self.config.nonnegative_prefixes
                wrong = [r for r, v in zip(regs, b[1:], strict=True)
                         if spec.kind == "loss"
                         and ((neg and v > 0 and r.startswith(neg))
                              or (pos and v < 0 and r.startswith(pos)))]
                if not wrong:
                    break
                regs = [r for r in regs if r not in wrong]
            resid = y - X @ b
            dof = max(len(y) - len(b), 1)
            se = np.sqrt(np.diag(np.linalg.pinv(X.T @ X)) * (resid @ resid) / dof)
            coefs = dict(zip(("const", *regs), (float(v) for v in b), strict=True))
            tstats = {n: float(v / s) if s > 0 else float("nan")
                      for n, v, s in zip(("const", *regs), b, se, strict=True)}
            for r in spec.regressors:                 # dropped → no effect, no t-stat
                coefs.setdefault(r, 0.0)
                tstats.setdefault(r, 0.0)
            level, level_date = self._levels.get(spec.key, (float("nan"), None))
            self.fits[spec.key] = ClassFit(
                coefs=coefs, tstats=tstats,
                r2=float(1 - resid.var() / y.var()) if y.var() > 0 else 0.0,
                n=len(sub), level=level, level_date=level_date,
                mean=self._means.get(spec.key, float("nan")))
        return self

    def usable(self, key: str) -> bool:
        return key in self.fits and self.fits[key].r2 >= self.config.min_r2

    def forecast(self, horizon: int = 12) -> Forecast:
        """Per class: `<prefix>_<key>_<regressor>` elasticities, `_t_<regressor>`,
        `_r2`, `_n`, `_level` (latest), `_mean` (sample average), `_usable`."""
        if not self.fits:
            raise RuntimeError("Model is not fitted. Call fit() or from_fred() first.")
        rows: list[dict] = []

        def add(var: str, v: float) -> None:
            rows.append({"variable": var, "horizon": 0, "point": v,
                         "lower": np.nan, "upper": np.nan})

        for key, f in self.fits.items():
            for name, v in f.coefs.items():
                add(f"{self.prefix}_{key}_{name}", v)
                if name != "const":
                    add(f"{self.prefix}_{key}_t_{name}", f.tstats[name])
            add(f"{self.prefix}_{key}_r2", f.r2)
            add(f"{self.prefix}_{key}_n", float(f.n))
            add(f"{self.prefix}_{key}_level", f.level)
            add(f"{self.prefix}_{key}_mean", f.mean)
            add(f"{self.prefix}_{key}_usable", 1.0 if self.usable(key) else 0.0)
        vintage = max((f.level_date for f in self.fits.values() if f.level_date is not None),
                      default=None)
        return Forecast(model_id=self.model_id, frame=pd.DataFrame(rows),
                        vintage=None if vintage is None else vintage.date())

    def reproduce(self) -> ReproReport:
        """Recover known elasticities for every equation on a synthetic DGP."""
        rng = np.random.default_rng(self.config.seed)
        n = 2000
        frame = pd.DataFrame({c: rng.normal(0, 1, n)
                              for c in ("d_u", "d_vix", "sloos_card", "sloos_ci")})
        true: dict[str, dict[str, float]] = {}
        # drivers first — loss equations use them as regressors
        for spec in sorted(self.config.classes, key=lambda s: s.kind != "driver"):
            sign = -1.0 if spec.kind == "driver" else 1.0
            true[spec.key] = {r: sign * (0.2 + 0.1 * i) * (-1.0 if r.startswith("p_") else 1.0)
                              for i, r in enumerate(spec.regressors)}
            frame[spec.target] = (sum(b * frame[r] for r, b in true[spec.key].items())
                                  + rng.normal(0, 0.1, n))
        self.fit(Panel(frame=frame, source="synthetic"))
        err = max(abs(self.fits[k].coefs[r] - b) for k, t in true.items() for r, b in t.items())
        return ReproReport(target="ABF satellite elasticity recovery",
                           achieved=float(err), expected=0.0, tolerance=0.05)
