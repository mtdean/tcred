"""Consumer credit by segment: delinquency satellites by borrower age and state.

`abf_collateral` gives one loss sensitivity per asset class. The same shock
does not land evenly on borrowers, so this model fits the same CLASS-style
satellites — 4-quarter changes in a delinquency rate on 4-quarter changes in
the scenario variables — one per segment of the NY Fed Consumer Credit Panel:

**By age** (2000+; flow of balances into 90+ days late, by borrower age band):

    all debt, credit cards    Δdq(age) ~ Δu
    auto loans                Δdq(age) ~ Δu + %Δ used-car prices
    mortgages                 Δdq(age) ~ Δu + %Δ home prices

Student loans by age are published but not modelled: delinquency there has
followed federal payment policy, not the labor market (see `abf_collateral`).

**By state** (2003+; the eleven large states the report covers), three linked
equations per state so a scenario can be national or regional:

    state unemployment   Δu(state)   ~ Δu(national)               (cyclical beta)
    state home prices    %ΔHPI(state) ~ %ΔHPI(national)           (housing beta)
    state delinquency    Δdq(state)  ~ Δu(state) + %ΔHPI(state)   (flow into 90+, all debt)

A national shock reaches a state through its two betas; a regional shock adds
directly to that state's unemployment or home prices.

Sample leaves out the pandemic quarters as in `stress_satellites`. An equation
whose R² is below `min_r2` is reported but applies no shock. A price term that
comes out positive in a delinquency equation (prices fall → delinquency falls;
same-year price changes are collinear with unemployment and delinquency lags
them) is dropped and the equation refit, so a price slider can never help
losses by falling.

What this is not: age and geography only. Income and credit score are not in
this report, and the series are averages over every lender, not a pool.

References: Hirtle, Kovner, Vickery & Bhanot (2016), CLASS model (see
`abf_collateral`) for the satellite form; Lee & van der Klaauw (2010), "An
introduction to the FRBNY Consumer Credit Panel," FRB New York Staff Report
479, for the data.

Reproduction target (offline): recover known elasticities for every equation
on a synthetic change-regression DGP (max |b̂ − b| ≤ 0.05).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from macrobot.data.base import Panel
from macrobot.models.base import ReproReport
from macrobot.models.credit.abf_collateral import (
    ABFCollateralConfig,
    ABFCollateralModel,
    AssetClassSpec,
)

AGE_BANDS: tuple[tuple[str, str], ...] = (
    ("1829", "18-29"), ("3039", "30-39"), ("4049", "40-49"),
    ("5059", "50-59"), ("6069", "60-69"), ("70P", "70+"),
)
# product tag → (label, extra regressors beyond Δu)
AGE_PRODUCTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "ALL": ("All debt", ()),
    "CC": ("Credit cards", ()),
    "AUTO": ("Auto loans", ("p_car",)),
    "MORTGAGE": ("Mortgages", ("p_hpi",)),
}
STATES: dict[str, str] = {
    "AZ": "Arizona", "CA": "California", "FL": "Florida", "IL": "Illinois",
    "MI": "Michigan", "NJ": "New Jersey", "NV": "Nevada", "NY": "New York",
    "OH": "Ohio", "PA": "Pennsylvania", "TX": "Texas",
}
# National scenario variables the segment equations lean on (FRED ids).
NATIONAL = {"p_hpi": "CSUSHPISA", "p_car": "CUSR0000SETA02"}


def _segment_specs() -> tuple[AssetClassSpec, ...]:
    out: list[AssetClassSpec] = []
    for code in STATES:                                   # drivers first
        lc = code.lower()
        out.append(AssetClassSpec(f"st_{lc}_u", f"{code} unemployment", "driver", f"u_{lc}",
                                  ("d_u",), "state unemployment rate", f"fred:{code}UR"))
        out.append(AssetClassSpec(f"st_{lc}_hpi", f"{code} home prices", "driver", f"h_{lc}",
                                  ("p_hpi",), "FHFA all-transactions index",
                                  f"fred:{code}STHPI"))
    for code in STATES:
        lc = code.lower()
        out.append(AssetClassSpec(f"st_{lc}", STATES[code], "loss", f"d_st_{lc}",
                                  (f"u_{lc}", f"h_{lc}"), "flow into 90+ days late, all debt",
                                  f"nyfed:HHDC_ST_NEW90_{code}"))
    for prod, (plabel, extra) in AGE_PRODUCTS.items():
        for band, blabel in AGE_BANDS:
            out.append(AssetClassSpec(
                f"age_{prod.lower()}_{band.lower()}", f"{plabel}, {blabel}", "loss",
                f"d_age_{prod.lower()}_{band.lower()}", ("d_u", *extra),
                f"flow into 90+ days late, {plabel.lower()}",
                f"nyfed:HHDC_AGE_{prod}_{band}"))
    return tuple(out)


@dataclass(frozen=True)
class ConsumerSegmentConfig(ABFCollateralConfig):
    sample_start: date = date(2000, 1, 1)
    classes: tuple[AssetClassSpec, ...] = field(default_factory=_segment_specs)
    nonpositive_prefixes: tuple[str, ...] = ("p_", "h_")
    not_modelled: tuple[tuple[str, str], ...] = (
        ("Income", "not in the NY Fed report; zip-income and survey sources are separate"),
        ("Credit score", "performance by score is not in the report"),
        ("Student loans by age", "follows federal payment policy, not the labor market"),
        ("Other 39 states", "the quarterly report covers eleven large states"),
    )


class ConsumerSegmentModel(ABFCollateralModel):
    """OLS delinquency satellites by borrower age band and by state."""

    model_id = "consumer_segments"
    prefix = "seg"
    config: ConsumerSegmentConfig

    def __init__(self, config: ConsumerSegmentConfig | None = None) -> None:
        super().__init__(config or ConsumerSegmentConfig())

    def required_series(self) -> list[str]:
        return (["UNRATE", *NATIONAL.values()]
                + [c.source.split(":", 1)[1] for c in self.config.classes])

    @classmethod
    def from_fred(cls, config: ConsumerSegmentConfig | None = None, *,  # type: ignore[override]
                  start: date | None = None, end: date | None = None,
                  ) -> ConsumerSegmentModel:
        from macrobot.data.fred import FredSource
        from macrobot.data.nyfed_hhdc import NYFedHouseholdDebtSource

        cfg = config or ConsumerSegmentConfig()
        fred, hhdc = FredSource(), NYFedHouseholdDebtSource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 1, 1, 1)}
        if end is not None:
            fetch["end"] = end

        def q(sid: str) -> pd.Series:
            return fred.get_series(sid, **fetch).values.astype(float).resample("QE").mean()

        frame = pd.DataFrame({"d_u": q("UNRATE").diff(4)})
        for target, sid in NATIONAL.items():
            frame[target] = np.log(q(sid)).diff(4) * 100.0
        levels: dict[str, tuple[float, pd.Timestamp]] = {}
        means: dict[str, float] = {}
        for spec in cfg.classes:
            provider, sid = spec.source.split(":", 1)
            if provider == "nyfed":
                s = hhdc.get_series(sid, **fetch).values.astype(float)
                s.index = s.index + pd.offsets.QuarterEnd(0)
            else:
                s = q(sid)
            # a state unemployment *rate* changes in points, not per cent
            cls._add_target(frame, spec, s, cfg, levels, means,
                            pct=spec.target.startswith("h_"))
        frame = frame[frame.index >= pd.Timestamp(cfg.sample_start)]
        model = cls(cfg)
        model._levels = levels
        model._means = means
        model.fit(Panel(frame=frame, source="fred+nyfed"))
        return model

    def reproduce(self) -> ReproReport:
        """Recover known elasticities for every equation on a synthetic DGP."""
        rng = np.random.default_rng(self.config.seed)
        n = 2000
        frame = pd.DataFrame({c: rng.normal(0, 1, n) for c in ("d_u", "p_hpi", "p_car")})
        true: dict[str, dict[str, float]] = {}
        for spec in sorted(self.config.classes, key=lambda s: s.kind != "driver"):
            true[spec.key] = {r: (0.2 + 0.1 * i) * (-1.0 if r[:2] in ("p_", "h_") else 1.0)
                              for i, r in enumerate(spec.regressors)}
            frame[spec.target] = (sum(b * frame[r] for r, b in true[spec.key].items())
                                  + rng.normal(0, 0.1, n))
        self.fit(Panel(frame=frame, source="synthetic"))
        err = max(abs(self.fits[k].coefs[r] - b) for k, t in true.items() for r, b in t.items())
        return ReproReport(target="consumer segment elasticity recovery",
                           achieved=float(err), expected=0.0, tolerance=0.05)
