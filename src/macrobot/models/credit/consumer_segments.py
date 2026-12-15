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

**By state**, linked equations per state so a scenario can be national or
regional (all 50 states and DC):

    state unemployment   Δu(state)    ~ Δu(national)              (cyclical beta)
    state home prices    %ΔHPI(state) ~ %ΔHPI(national)           (housing beta)
    mortgage delinquency Δdq(state)   ~ Δu(state) + %ΔHPI(state)  (Philadelphia Fed, 2005+)
    auto delinquency     Δdq(state)   ~ Δu(state) + %Δ used-car prices
    all-debt flow        Δdq(state)   ~ Δu(state) + %ΔHPI(state)  (NY Fed, 2003+, 11 states)

A national shock reaches a state through its two betas; a regional shock adds
directly to that state's unemployment or home prices.

**By credit score and by neighbourhood income** (national; Philadelphia Fed
Consumer Credit Explorer, 2005+ and 2014+), for all debt, cards, auto loans
and mortgages:

    Δdq(prime | nonprime)                      ~ Δu (+ prices)
    Δdq(low-and-moderate | middle-and-upper)   ~ Δu (+ prices)
    Δ share of consumers who are subprime      ~ Δu          (migration)

Two measures are in play and are not comparable in level: the NY Fed tables
are the *flow* of balances into 90+ days late; the Philadelphia Fed series are
the *stock* share of borrowers with severely delinquent debt, which moves more
slowly (card debt in particular stays on file long after charge-off, and its
stock barely responds to the cycle). A credit score already reflects
delinquency, so delinquency *within* the prime band hardly moves — the cycle
shows up as nonprime performance and as migration into subprime. Score
segments drop the four quarters after the 2025Q2 switch to VantageScore 4.0.
The income cut starts in 2014: its sample has no recession outside the
excluded pandemic quarters, so treat those sensitivities as weak evidence.

Sample leaves out the pandemic quarters as in `stress_satellites`. An equation
whose R² is below `min_r2` is reported but applies no shock. A price term that
comes out positive in a delinquency equation (prices fall → delinquency falls;
same-year price changes are collinear with unemployment and delinquency lags
them) is dropped and the equation refit, so a price slider can never help
losses by falling; a negative unemployment term is dropped the same way.

What this is not: income is the borrower's census tract, not the borrower;
score is two bands; and every series averages over all lenders, not a pool.

References: Hirtle, Kovner, Vickery & Bhanot (2016), CLASS model (see
`abf_collateral`) for the satellite form; Lee & van der Klaauw (2010), "An
introduction to the FRBNY Consumer Credit Panel," FRB New York Staff Report
479, for the data; Federal Reserve Bank of Philadelphia, Consumer Credit
Explorer, for the state, score and income indicators.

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
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
# States with the NY Fed all-debt flow series.
FLOW_STATES = ("AZ", "CA", "FL", "IL", "MI", "NJ", "NV", "NY", "OH", "PA", "TX")
# State measures: key → (label, measure, series template, extra regressor template)
STATE_MEASURES: dict[str, tuple[str, str, str, str]] = {
    "mort": ("Mortgages", "share of mortgage borrowers severely delinquent",
             "cce:CCE_{code}_ALL_MORT_DPD90", "h_{lc}"),
    "auto": ("Auto loans", "share of auto borrowers severely delinquent",
             "cce:CCE_{code}_ALL_AUTO_DPD90", "p_car"),
    "flow": ("All debt (flow, 11 states)", "flow into 90+ days late, all debt",
             "nyfed:HHDC_ST_NEW90_{code}", "h_{lc}"),
}
# Philadelphia Fed products: key → (label, field prefix, extra regressors)
CCE_PRODUCTS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "tot": ("All debt", "TOTDEBT", ()),
    "card": ("Credit cards", "CARD", ()),
    "auto": ("Auto loans", "AUTO", ("p_car",)),
    "mort": ("Mortgages", "MORT", ("p_hpi",)),
}
SCORE_BANDS: dict[str, tuple[str, str]] = {
    "prime": ("Prime", "SCORE_PRIME"), "nonprime": ("Nonprime", "SCORE_NONPRIME")}
INCOME_BANDS: dict[str, tuple[str, str]] = {
    "lowmod": ("Low & moderate income areas", "INC_LOWMOD"),
    "midup": ("Middle & upper income areas", "INC_MIDUP")}
# 4-quarter changes that straddle the 2025Q2 credit-score model switch.
SCORE_BREAK = (date(2025, 4, 1), date(2026, 3, 31))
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
    for mkey, (_, measure, template, extra) in STATE_MEASURES.items():
        for code in (FLOW_STATES if mkey == "flow" else STATES):
            lc = code.lower()
            key = f"st_{lc}" if mkey == "flow" else f"st_{lc}_{mkey}"
            out.append(AssetClassSpec(key, STATES[code], "loss", f"d_{key}",
                                      (f"u_{lc}", extra.format(lc=lc)), measure,
                                      template.format(code=code)))
    for prod, (plabel, age_extra) in AGE_PRODUCTS.items():
        for band, blabel in AGE_BANDS:
            out.append(AssetClassSpec(
                f"age_{prod.lower()}_{band.lower()}", f"{plabel}, {blabel}", "loss",
                f"d_age_{prod.lower()}_{band.lower()}", ("d_u", *age_extra),
                f"flow into 90+ days late, {plabel.lower()}",
                f"nyfed:HHDC_AGE_{prod}_{band}"))
    for prefix, bands in (("score", SCORE_BANDS), ("inc", INCOME_BANDS)):
        for prod, (plabel, field_, cce_extra) in CCE_PRODUCTS.items():
            for band, (blabel, tag) in bands.items():
                key = f"{prefix}_{prod}_{band}"
                out.append(AssetClassSpec(
                    key, f"{plabel}, {blabel.lower()}", "loss", f"d_{key}", ("d_u", *cce_extra),
                    "share of borrowers severely delinquent",
                    f"cce:CCE_US_{tag}_{field_}_DPD90"))
    out.append(AssetClassSpec("mix_subprime", "Consumers with a subprime score", "loss",
                              "d_mix_subprime", ("d_u",), "share of consumers",
                              "cce:CCE_US_ALL_SUBPRIME_P"))
    return tuple(out)


@dataclass(frozen=True)
class ConsumerSegmentConfig(ABFCollateralConfig):
    sample_start: date = date(2000, 1, 1)
    classes: tuple[AssetClassSpec, ...] = field(default_factory=_segment_specs)
    nonpositive_prefixes: tuple[str, ...] = ("p_", "h_")
    nonnegative_prefixes: tuple[str, ...] = ("d_u", "u_")
    not_modelled: tuple[tuple[str, str], ...] = (
        ("Borrower income", "only neighbourhood income is public"),
        ("Finer score bands", "public data splits prime / nonprime only"),
        ("Student loans", "follow federal payment policy, not the labor market"),
        ("Card delinquency by state", "the public stock measure barely moves with the cycle"),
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
        from macrobot.data.phil_cce import PhilFedCCESource

        cfg = config or ConsumerSegmentConfig()
        fred, hhdc, cce = FredSource(), NYFedHouseholdDebtSource(), PhilFedCCESource()
        fetch: dict[str, date] = {"start": date(cfg.sample_start.year - 1, 1, 1)}
        if end is not None:
            fetch["end"] = end

        def q(sid: str) -> pd.Series:
            return fred.get_series(sid, **fetch).values.astype(float).resample("QE").mean()

        # Collect columns, frame once (hundreds of equations); index = UNRATE's.
        cols: dict[str, pd.Series] = {"d_u": q("UNRATE").diff(4)}
        base_index = cols["d_u"].index
        for target, sid in NATIONAL.items():
            cols[target] = np.log(q(sid)).diff(4) * 100.0
        levels: dict[str, tuple[float, pd.Timestamp]] = {}
        means: dict[str, float] = {}
        for spec in cfg.classes:
            provider, sid = spec.source.split(":", 1)
            if provider in ("nyfed", "cce"):
                src = hhdc if provider == "nyfed" else cce
                try:
                    s = src.get_series(sid, **fetch).values.astype(float)
                except Exception:
                    if provider == "cce" and sid.startswith("CCE_M"):
                        continue          # a listed metro whose file is not published
                    raise
                s.index = s.index + pd.offsets.QuarterEnd(0)
            else:
                s = q(sid)
            # a state unemployment *rate* changes in points, not per cent
            cls._add_target(cols, spec, s, cfg, levels, means,
                            pct=spec.target.startswith("h_"))
            if "_SCORE_" in sid and spec.target in cols:
                lo, hi = (pd.Timestamp(d) for d in SCORE_BREAK)
                c = cols[spec.target]
                cols[spec.target] = c.mask((c.index >= lo) & (c.index <= hi))
        frame = pd.DataFrame(cols).reindex(base_index)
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


# --- metro areas -------------------------------------------------------------------------

# Metro measures: key → (label, measure, field, extra regressors)
METRO_MEASURES: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "mort": ("Mortgages", "share of mortgage borrowers severely delinquent", "MORT",
             ("p_hpi",)),
    "auto": ("Auto loans", "share of auto borrowers severely delinquent", "AUTO", ()),
}


def metro_specs(metros: dict[str, str]) -> tuple[AssetClassSpec, ...]:
    """One equation per metro and measure, on the *national* scenario variables
    (a reduced-form metro beta; there is no metro-level driver chain)."""
    return tuple(
        AssetClassSpec(f"{code.lower()}_{mkey}", name, "loss", f"d_{code.lower()}_{mkey}",
                       ("d_u", *extra), measure, f"cce:CCE_{code}_ALL_{field_}_DPD90")
        for code, name in metros.items()
        for mkey, (_, measure, field_, extra) in METRO_MEASURES.items())


@dataclass(frozen=True)
class ConsumerMetroConfig(ConsumerSegmentConfig):
    # Filled from the Consumer Credit Explorer's metro list by `from_fred`.
    classes: tuple[AssetClassSpec, ...] = ()
    not_modelled: tuple[tuple[str, str], ...] = ()


class ConsumerMetroModel(ConsumerSegmentModel):
    """Mortgage and auto delinquency betas to the national cycle for every
    metro area in the Philadelphia Fed Consumer Credit Explorer (2005+).

    Same satellites as `ConsumerSegmentModel` (see the module docstring for the
    method, sample and references), in reduced form: Δdq(metro) ~ Δu(national)
    (+ national %ΔHPI for mortgages). Small metros are noisy; an equation below
    `min_r2` applies no shock.

    Reproduction target (offline): recover known elasticities on a synthetic
    change-regression DGP (max |b̂ − b| ≤ 0.05).
    """

    model_id = "consumer_metros"
    prefix = "metro"
    config: ConsumerMetroConfig

    def __init__(self, config: ConsumerMetroConfig | None = None) -> None:
        ABFCollateralModel.__init__(self, config or ConsumerMetroConfig())

    @classmethod
    def from_fred(cls, config: ConsumerMetroConfig | None = None, *,  # type: ignore[override]
                  start: date | None = None, end: date | None = None,
                  ) -> ConsumerMetroModel:
        from dataclasses import replace

        from macrobot.data.phil_cce import PhilFedCCESource

        cfg = config or ConsumerMetroConfig()
        if not cfg.classes:
            cfg = replace(cfg, classes=metro_specs(PhilFedCCESource().metros()))
        return super().from_fred(cfg, start=start, end=end)  # type: ignore[return-value]

    def reproduce(self) -> ReproReport:
        from dataclasses import replace

        demo = replace(self.config, classes=metro_specs({"M1": "One", "M2": "Two"}))
        return ConsumerSegmentModel(demo).reproduce()
