"""Generic ABF structures: turn a collateral-loss stress into tranche cushion.

`abf_collateral` says how much an asset class's loss rate moves in a scenario.
A tranche holder needs the next step: how much of the protection that stress
uses up. This layer holds one *generic* deal per asset class and re-measures
each tranche's cushion under the scenario.

Two structure kinds:

**loss_multiple** (consumer, mortgage, CRE and corporate-loan pools). A tranche
is described the way rating agencies size it — by the multiple of the
base-case lifetime pool loss it can absorb before taking a loss (hard
enhancement plus excess spread). Under a scenario:

    annual stress multiple   m = 1 + beta · Δloss / max(level, average)
    lifetime stress multiple M = 1 + (m − 1) · min(stress_years, WAL) / WAL
                                 (M = m for revolving pools)
    stressed lifetime loss     = base loss × M
    cushion remaining          = tranche multiple / M        (< 1 → principal loss)

Δloss, level and average come from the matching `abf_collateral` class. The
denominator is the larger of the current reading and the through-the-cycle
average, so a class sitting near zero today (bank mortgage charge-offs) does
not produce an absurd multiple. `stress_years` is how long the elevated loss
rate lasts; a short deal absorbs all of it, a long deal only part.

"Headroom used" is the share of the distance to a principal loss the scenario
consumes: (M − 1) / (tranche multiple − 1). 0% = untouched, 100% = first dollar
of loss. Status follows it: intact, eroding (≥ `watch_used`), at risk
(≥ `at_risk_used`), loss (≥ 100%). It is not a rating forecast.

**dscr** (oil and gas PDP). Cash flow moves with unhedged commodity prices,
levered by fixed operating costs:

    Δcash flow % = (1 − hedge) · (w_oil·Δoil% + (1 − w_oil)·Δgas%) / (1 − opex share)
    stressed DSCR = DSCR · (1 + Δcash flow)

Headroom used is the share of the distance from the base DSCR down to 1.0×;
a DSCR below the cash-trap trigger reads at risk, below 1.0× a shortfall.

**Every number in `GENERIC_STRUCTURES` is an illustrative assumption**, set in
the range of recent public deals and published rating-agency loss-coverage
multiples; none is estimated here and none describes a specific transaction.
They are config so a desk can add its own deals (`synthesis/desk_inputs.py`
reads them from the git-ignored `data/desk/private/abf_deals.csv`). Aircraft,
data-center and royalty structures are not included: there is no public
driver to stress them with.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class TrancheSpec:
    rating: str
    multiple: float            # loss_multiple: × base lifetime loss absorbed; dscr: DSCR (×)


@dataclass(frozen=True)
class StructureSpec:
    key: str
    label: str
    asset_class: str           # `abf_collateral` class key that drives it
    kind: str                  # "loss_multiple" | "dscr"
    tranches: tuple[TrancheSpec, ...]
    base_loss_pct: float = 0.0     # base-case lifetime pool loss (annual rate if revolving)
    wal_years: float = 3.0
    revolving: bool = False
    stress_beta: float = 1.0       # pool cyclicality vs the aggregate series
    # dscr only
    hedge_ratio: float = 0.0
    oil_weight: float = 0.5
    opex_share: float = 0.35
    cash_trap_dscr: float = 1.25
    note: str = ""


def _t(**multiples: float) -> tuple[TrancheSpec, ...]:
    return tuple(TrancheSpec(r, m) for r, m in multiples.items())


GENERIC_STRUCTURES: tuple[StructureSpec, ...] = (
    StructureSpec("card_trust", "Credit card master trust", "cards", "loss_multiple",
                  _t(AAA=4.5, A=3.0, BBB=2.0), base_loss_pct=3.8, revolving=True,
                  note="base = annual charge-off rate; multiples on the annual rate"),
    StructureSpec("consumer_unsecured", "Unsecured consumer / marketplace", "personal",
                  "loss_multiple", _t(AAA=4.0, AA=3.2, A=2.5, BBB=1.8, BB=1.4),
                  base_loss_pct=10.0, wal_years=1.5),
    StructureSpec("auto_prime", "Prime auto", "auto", "loss_multiple",
                  _t(AAA=5.0, AA=4.0, A=3.0, BBB=2.0, BB=1.5),
                  base_loss_pct=0.8, wal_years=2.0),
    StructureSpec("auto_subprime", "Subprime auto", "auto", "loss_multiple",
                  _t(AAA=3.0, AA=2.5, A=2.0, BBB=1.6, BB=1.3),
                  base_loss_pct=15.0, wal_years=2.0),
    StructureSpec("student_private", "Private student loans", "student", "loss_multiple",
                  _t(AAA=4.0, A=2.5, BBB=1.8), base_loss_pct=7.0, wal_years=5.0),
    StructureSpec("non_qm", "Non-QM RMBS", "resi", "loss_multiple",
                  _t(AAA=20.0, AA=14.0, A=10.0, BBB=6.5, BB=4.0, B=2.3),
                  base_loss_pct=1.5, wal_years=4.0),
    StructureSpec("cre_clo", "CRE CLO", "cre", "loss_multiple",
                  _t(AAA=14.0, AA=9.0, A=6.5, BBB=4.3, BB=2.7),
                  base_loss_pct=3.0, wal_years=3.0),
    StructureSpec("bsl_clo", "BSL CLO", "corp_loans", "loss_multiple",
                  _t(AAA=7.0, AA=5.0, A=3.7, BBB=2.5, BB=1.6),
                  base_loss_pct=4.5, wal_years=5.0,
                  note="base ≈ 2.5% annual defaults × 35% severity × 5y"),
    StructureSpec("mm_clo", "Middle-market CLO", "corp_loans", "loss_multiple",
                  _t(AAA=6.0, AA=4.6, A=3.4, BBB=2.4, BB=1.6),
                  base_loss_pct=7.0, wal_years=4.5),
    StructureSpec("equipment", "Equipment ABS", "leases", "loss_multiple",
                  _t(AAA=5.0, AA=4.0, A=3.0, BBB=2.0, BB=1.5),
                  base_loss_pct=2.5, wal_years=2.5),
    StructureSpec("pdp", "Oil & gas PDP", "oil", "dscr",
                  _t(A=1.9, BBB=1.6, BB=1.35), hedge_ratio=0.75, oil_weight=0.5,
                  opex_share=0.35, cash_trap_dscr=1.25,
                  note="75% of volumes hedged; cash flow levered by fixed operating costs"),
)


def default_structures() -> tuple[StructureSpec, ...]:
    """Generic structures plus the desk's own deals from `data/desk/private/`."""
    import warnings

    from macrobot.synthesis.desk_inputs import DeskInputError, load_desk_deals

    try:
        return GENERIC_STRUCTURES + load_desk_deals()
    except DeskInputError as exc:
        # A bad desk file must not stop the daily refresh: fall back to the
        # generic set, and let scripts/check_desk_inputs.py name the problems.
        warnings.warn(f"desk deals ignored, file has problems:\n{exc}", stacklevel=2)
        return GENERIC_STRUCTURES


@dataclass(frozen=True)
class AbfStructureConfig:
    structures: tuple[StructureSpec, ...] = field(default_factory=default_structures)
    stress_years: float = 2.0      # how long the elevated loss rate lasts
    min_multiple: float = 0.1      # floor on a stress multiple (benign scenarios)
    watch_used: float = 0.25       # headroom used at which a tranche reads "eroding"
    at_risk_used: float = 0.50     # … and "at risk"


def structures_block(config: AbfStructureConfig | None = None) -> dict:
    """Plain-JSON form of the config for the stress kit."""
    cfg = config or AbfStructureConfig()
    return {"stress_years": cfg.stress_years, "min_multiple": cfg.min_multiple,
            "watch_used": cfg.watch_used, "at_risk_used": cfg.at_risk_used,
            "structures": [asdict(s) for s in cfg.structures]}


def _status(block: dict, used: float) -> str:
    return ("loss" if used >= 1.0 else "at risk" if used >= block["at_risk_used"] else
            "eroding" if used >= block["watch_used"] else "intact")


def structure_response(block: dict, classes: list[dict],
                       abf_out: dict[str, dict]) -> list[dict]:
    """Tranche cushion per generic structure, given the scenario's asset-class
    results (`abf_out[key]["delta"]`) and the class metadata (level, mean)."""
    by_key = {c["key"]: c for c in classes}
    out = []
    for s in block["structures"]:
        cls = by_key.get(s["asset_class"])
        if cls is None or s["asset_class"] not in abf_out:
            continue
        delta = abf_out[s["asset_class"]]["delta"]
        if s["kind"] == "dscr":
            oil = delta
            gas = abf_out.get("gas", {}).get("delta", oil)
            price = s["oil_weight"] * oil + (1.0 - s["oil_weight"]) * gas
            cash = (1.0 - s["hedge_ratio"]) * price / (1.0 - s["opex_share"])
            tranches = []
            for t in s["tranches"]:
                dscr = max(t["multiple"] * (1.0 + cash / 100.0), 0.0)
                used = ((t["multiple"] - dscr) / (t["multiple"] - 1.0)
                        if t["multiple"] > 1.0 else 1.0)
                status = ("loss" if dscr < 1.0 else
                          "at risk" if dscr < s["cash_trap_dscr"] else _status(block, used))
                tranches.append({"rating": t["rating"], "base": t["multiple"],
                                 "stressed": dscr, "used": used, "status": status})
            out.append({"key": s["key"], "kind": "dscr", "price_pct": price,
                        "cash_flow_pct": cash, "tranches": tranches})
            continue
        denom = max(cls.get("level") or 0.0, cls.get("mean") or 0.0)
        m = 1.0 + s["stress_beta"] * delta / denom if denom > 0 else 1.0
        m = max(m, block["min_multiple"])
        frac = (1.0 if s["revolving"]
                else min(block["stress_years"], s["wal_years"]) / s["wal_years"])
        life = 1.0 + (m - 1.0) * frac
        tranches = []
        for t in s["tranches"]:
            used = (life - 1.0) / (t["multiple"] - 1.0) if t["multiple"] > 1.0 else 1.0
            tranches.append({"rating": t["rating"], "base": t["multiple"],
                             "stressed": t["multiple"] / life, "used": used,
                             "status": _status(block, used)})
        out.append({"key": s["key"], "kind": "loss_multiple", "annual_multiple": m,
                    "life_multiple": life, "stressed_loss_pct": s["base_loss_pct"] * life,
                    "tranches": tranches})
    return out
