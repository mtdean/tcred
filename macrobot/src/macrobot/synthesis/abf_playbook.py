"""ABF regime playbook: where is spread best paid for the cushion a regime uses?

For every scenario in the stress kit's library (the "regimes") and every rated
tranche of the generic structures, this layer joins

- the **spread** the desk marks for that tranche (`data/desk/abf_spreads.csv`,
  a file the desk maintains; rows tagged `source=generic` are seeded indicative
  levels, not market data), and
- the **headroom used** by the regime (`abf_structures.structure_response`),

into one number: **spread per point of headroom used**

    score = spread_bp / max(headroom used in points, floor_used_pp)

The floor stops an untouched tranche scoring infinity: in a benign regime every
tranche sits on the floor and the ranking collapses to spread alone, which is
the right answer when nothing is stressed. A tranche the regime puts "at risk"
or into "loss" is never a pick, whatever it pays. A structure whose asset
class has no usable loss equation (student loans today) is listed unranked:
its cushion never moves because there is no model, not because it is safe.

Each structure is represented by its best eligible tranche (the "pick"), and
structures are ranked by that score within each regime. Two rate flags ride
along, because a regime moves rates as well as losses:

- fixed coupon → price mark ≈ −WAL × Δ10y (duration approximated by WAL);
  floating coupon → coupon change = Δ policy rate;
- extension risk is a structure-level label (`EXTENSION_RISK`): how much the
  deal's life lengthens when prepayments slow or loans are extended.

What it does not do: move each asset class's *spread* in the regime (there is
no public history of tranche spreads by asset class to estimate that from), so
this ranks carry against fundamental cushion, not mark-to-market.

Method reference for spread-per-unit-of-risk rankings: this is the tranche
analogue of carry-to-risk screens; the loss side is the CLASS-style satellite
chain documented in `abf_collateral` (Hirtle et al. 2016).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from macrobot.config import SETTINGS
from macrobot.synthesis.stress_kit import stress_response

SPREADS_PATH = SETTINGS.repo_root / "data" / "desk" / "abf_spreads.csv"

# How much a deal's life lengthens when prepayments slow / loans get extended.
EXTENSION_RISK: dict[str, str] = {
    "card_trust": "low", "consumer_unsecured": "low", "auto_prime": "low",
    "auto_subprime": "low", "equipment": "low", "student_private": "medium",
    "bsl_clo": "medium", "mm_clo": "medium", "pdp": "medium",
    "non_qm": "high", "cre_clo": "high",
}


@dataclass(frozen=True)
class SpreadMark:
    structure: str
    rating: str
    spread_bp: float
    coupon: str                # "fixed" | "floating"
    as_of: str = ""
    source: str = "generic"


@dataclass(frozen=True)
class PlaybookConfig:
    floor_used_pp: float = 5.0             # headroom-used floor in the score (points)
    avoid_statuses: tuple[str, ...] = ("at risk", "loss")
    extension_risk: dict[str, str] = field(default_factory=lambda: _extension_risk())


def _extension_risk() -> dict[str, str]:
    from macrobot.synthesis.desk_inputs import desk_extension_risk

    return {**EXTENSION_RISK, **desk_extension_risk()}


def load_spreads(path: Path | None = None) -> list[SpreadMark]:
    """Spread marks. With no `path`: the generic file, with any rows in the private
    desk file (`data/desk/private/abf_spreads.csv`) replacing generic rows of the
    same (structure, rating) and adding the rest. With a `path`: that file only.
    Lines starting with `#` are comments."""
    if path is None:
        from macrobot.synthesis.desk_inputs import SPREADS_FILE

        merged = {(m.structure, m.rating): m for m in _read_spreads(SPREADS_PATH)}
        private = SETTINGS.desk_private_dir / SPREADS_FILE
        try:
            merged.update({(m.structure, m.rating): m for m in _read_spreads(private)})
        except (ValueError, KeyError) as exc:
            import warnings

            warnings.warn(f"desk spread marks ignored ({private.name}): {exc}", stacklevel=2)
        return list(merged.values())
    return _read_spreads(path)


def _read_spreads(p: Path) -> list[SpreadMark]:
    if not p.exists():
        return []
    with p.open(newline="") as fh:
        rows = csv.DictReader(line for line in fh if not line.lstrip().startswith("#"))
        out = []
        for r in rows:
            coupon = (r.get("coupon") or "fixed").strip().lower()
            if coupon not in ("fixed", "floating"):
                raise ValueError(f"{p.name}: coupon must be fixed or floating, got {coupon!r}")
            out.append(SpreadMark(r["structure"].strip(), r["rating"].strip(),
                                  float(r["spread_bp"]), coupon,
                                  (r.get("as_of") or "").strip(),
                                  (r.get("source") or "generic").strip()))
    return out


def build_playbook(kit: dict, marks: list[SpreadMark],
                   config: PlaybookConfig | None = None) -> dict | None:
    """Rank the generic structures by spread per point of headroom used under
    each kit preset. None when the kit has no ABF block or there are no marks."""
    cfg = config or PlaybookConfig()
    abf = kit.get("abf")
    if not abf or not marks:
        return None
    specs = {s["key"]: s for s in abf["structures"]["structures"]}
    usable = {c["key"]: c["usable"] for c in abf["classes"]}
    by_tranche = {(m.structure, m.rating): m for m in marks}
    regimes = []
    for preset in kit.get("presets", []):
        res = stress_response(kit, preset["inputs"])
        d_10y_pp = res["deltas"]["d_10y_bp"] / 100.0
        d_policy_bp = res["deltas"]["d_policy_bp"]
        rows = []
        for s in res["abf_structures"]:
            spec = specs[s["key"]]
            tranches = []
            for t in s["tranches"]:
                mark = by_tranche.get((s["key"], t["rating"]))
                if mark is None:
                    continue
                used_pp = max(t["used"], 0.0) * 100.0
                avoid = t["status"] in cfg.avoid_statuses
                tranches.append({
                    "rating": t["rating"], "spread_bp": mark.spread_bp,
                    "coupon": mark.coupon, "source": mark.source, "as_of": mark.as_of,
                    "used": t["used"], "status": t["status"], "avoid": avoid,
                    "score": mark.spread_bp / max(used_pp, cfg.floor_used_pp),
                })
            if not tranches:
                continue
            # No usable loss equation → the cushion never moves; that is absence
            # of a model, not safety, so the structure is listed but not ranked.
            modelled = bool(usable.get(spec["asset_class"], False))
            eligible = [t for t in tranches if not t["avoid"]] if modelled else []
            pick = max(eligible, key=lambda t: t["score"]) if eligible else None
            coupon = tranches[0]["coupon"]
            rows.append({
                "key": s["key"], "label": spec["label"], "coupon": coupon,
                "extension": cfg.extension_risk.get(s["key"], "unknown"),
                "wal_years": spec["wal_years"],
                "rate_mark_pct": (-spec["wal_years"] * d_10y_pp if coupon == "fixed"
                                  else None),
                "coupon_change_bp": d_policy_bp if coupon == "floating" else None,
                "modelled": modelled,
                "pick": pick["rating"] if pick else None,
                "score": pick["score"] if pick else 0.0,
                "tranches": tranches,
            })
        rows.sort(key=lambda r: (r["modelled"], r["score"]), reverse=True)
        regimes.append({"name": preset["name"], "label": preset["label"],
                        "stance": res["stance"]["stance"],
                        "d_10y_bp": res["deltas"]["d_10y_bp"],
                        "d_policy_bp": d_policy_bp,
                        "d_unrate_pp": res["deltas"]["d_unrate_pp"],
                        "structures": rows})
    if not regimes:
        return None
    sources = sorted({m.source for m in marks})
    return {"version": 1, "floor_used_pp": cfg.floor_used_pp,
            "avoid_statuses": list(cfg.avoid_statuses),
            "spread_sources": sources,
            "spreads_as_of": max((m.as_of for m in marks), default=""),
            "all_generic": sources == ["generic"],
            "regimes": regimes}
