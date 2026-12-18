"""Desk inputs for the ABF playbook: spread marks and the user's own deals.

The playbook ships with generic placeholders (`data/desk/abf_spreads.csv`,
`abf_structures.GENERIC_STRUCTURES`). A desk replaces them by dropping two files
into `SETTINGS.desk_private_dir` (`data/desk/private/`, git-ignored, so real marks
and deal terms never reach the repository):

`abf_spreads.csv`: one row per tranche mark.

    structure,rating,spread_bp,coupon,as_of,source
    acme_auto_2025_1,AAA,52,fixed,2026-12-16,desk

A private row replaces the generic row with the same (structure, rating) and
otherwise adds to it. `structure` is a generic key (to re-mark a placeholder) or
a `deal_key` from `abf_deals.csv`.

`abf_deals.csv`: one row per tranche of each deal. Deal-level columns repeat on
every row of the deal and must agree.

    deal_key,label,asset_class,kind,rating,multiple,base_loss_pct,wal_years,
    revolving,stress_beta,extension_risk,hedge_ratio,oil_weight,opex_share,
    cash_trap_dscr,note

Desk deals are added to the generic structures (a `deal_key` may not reuse a
generic key), so the generic set stays as a benchmark. Field meanings and the
stress arithmetic are in `abf_structures`. `check_desk_inputs()` returns every
problem found, and `scripts/check_desk_inputs.py` prints them.
"""
from __future__ import annotations

import csv
from collections.abc import Iterator
from pathlib import Path

from macrobot.config import SETTINGS
from macrobot.synthesis.abf_structures import GENERIC_STRUCTURES, StructureSpec, TrancheSpec

SPREADS_FILE = "abf_spreads.csv"
DEALS_FILE = "abf_deals.csv"

# `abf_collateral` classes a deal can be driven by. Loss-multiple deals need a
# loss class; DSCR deals are driven by oil (and gas, if present).
LOSS_CLASSES = ("cards", "personal", "auto", "student", "resi", "cre", "corp_loans", "leases")
DSCR_CLASSES = ("oil",)
RATINGS = ("AAA", "AA", "A", "BBB", "BB", "B", "CCC", "NR")
EXTENSION_LEVELS = ("low", "medium", "high")

_DEAL_FIELDS = ("label", "asset_class", "kind", "base_loss_pct", "wal_years", "revolving",
                "stress_beta", "extension_risk", "hedge_ratio", "oil_weight", "opex_share",
                "cash_trap_dscr", "note")
_REQUIRED = ("deal_key", "label", "asset_class", "kind", "rating", "multiple")


class DeskInputError(ValueError):
    """A desk file is malformed; the message lists every problem found."""


def _rows(path: Path) -> Iterator[tuple[int, dict[str, str]]]:
    """CSV rows with `#` comment lines skipped; yields (line number, row)."""
    with path.open(newline="") as fh:
        lines = [(i, ln) for i, ln in enumerate(fh, start=1) if not ln.lstrip().startswith("#")]
    if not lines:
        return
    reader = csv.DictReader(ln for _, ln in lines)
    for (lineno, _), row in zip(lines[1:], reader, strict=False):
        yield lineno, {k.strip(): (v or "").strip() for k, v in row.items() if k}


def _num(raw: str, default: float, name: str, where: str, problems: list[str]) -> float:
    if raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        problems.append(f"{where}: {name} must be a number, got {raw!r}")
        return default


def _parse_deals(path: Path) -> tuple[list[StructureSpec], dict[str, str], list[str]]:
    problems: list[str] = []
    generic = {s.key for s in GENERIC_STRUCTURES}
    deals: dict[str, dict[str, str]] = {}
    tranches: dict[str, list[TrancheSpec]] = {}
    for lineno, r in _rows(path):
        where = f"{path.name}:{lineno}"
        missing = [c for c in _REQUIRED if not r.get(c)]
        if missing:
            problems.append(f"{where}: missing {', '.join(missing)}")
            continue
        key = r["deal_key"]
        if key in generic:
            problems.append(f"{where}: deal_key {key!r} reuses a generic structure key")
            continue
        if r["rating"] not in RATINGS:
            problems.append(f"{where}: rating {r['rating']!r} not in {', '.join(RATINGS)}")
        mult = _num(r["multiple"], 0.0, "multiple", where, problems)
        if mult <= 1.0:
            problems.append(f"{where}: multiple must be > 1 (got {r['multiple']})")
        deal = {f: r.get(f, "") for f in _DEAL_FIELDS}
        if key in deals:
            diff = [f for f in _DEAL_FIELDS if deals[key][f] != deal[f]]
            if diff:
                problems.append(f"{where}: deal {key!r} disagrees with its earlier rows on "
                                f"{', '.join(diff)}")
            if any(t.rating == r["rating"] for t in tranches[key]):
                problems.append(f"{where}: deal {key!r} lists rating {r['rating']} twice")
        else:
            deals[key] = deal
            tranches[key] = []
        tranches[key].append(TrancheSpec(r["rating"], mult))

    specs: list[StructureSpec] = []
    extension: dict[str, str] = {}
    for key, d in deals.items():
        where = f"{path.name}: deal {key!r}"
        kind = d["kind"]
        if kind not in ("loss_multiple", "dscr"):
            problems.append(f"{where}: kind must be loss_multiple or dscr, got {kind!r}")
            continue
        allowed = LOSS_CLASSES if kind == "loss_multiple" else DSCR_CLASSES
        if d["asset_class"] not in allowed:
            problems.append(f"{where}: asset_class {d['asset_class']!r} is not one of "
                            f"{', '.join(allowed)} for kind {kind}")
        revolving = d["revolving"].lower()
        if revolving not in ("", "true", "false"):
            problems.append(f"{where}: revolving must be true or false, got {d['revolving']!r}")
        base = _num(d["base_loss_pct"], 0.0, "base_loss_pct", where, problems)
        wal = _num(d["wal_years"], 3.0, "wal_years", where, problems)
        if kind == "loss_multiple" and base <= 0:
            problems.append(f"{where}: base_loss_pct must be > 0 for loss_multiple deals")
        if wal <= 0:
            problems.append(f"{where}: wal_years must be > 0")
        hedge = _num(d["hedge_ratio"], 0.0, "hedge_ratio", where, problems)
        oil_w = _num(d["oil_weight"], 0.5, "oil_weight", where, problems)
        opex = _num(d["opex_share"], 0.35, "opex_share", where, problems)
        for name, v in (("hedge_ratio", hedge), ("oil_weight", oil_w)):
            if not 0.0 <= v <= 1.0:
                problems.append(f"{where}: {name} must be in [0, 1]")
        if not 0.0 <= opex < 1.0:
            problems.append(f"{where}: opex_share must be in [0, 1)")
        ext = d["extension_risk"].lower()
        if ext and ext not in EXTENSION_LEVELS:
            problems.append(f"{where}: extension_risk must be low, medium or high")
        if ext:
            extension[key] = ext
        specs.append(StructureSpec(
            key=key, label=d["label"], asset_class=d["asset_class"], kind=kind,
            tranches=tuple(sorted(tranches[key],
                                  key=lambda t: RATINGS.index(t.rating)
                                  if t.rating in RATINGS else len(RATINGS))),
            base_loss_pct=base, wal_years=wal, revolving=revolving == "true",
            stress_beta=_num(d["stress_beta"], 1.0, "stress_beta", where, problems),
            hedge_ratio=hedge, oil_weight=oil_w, opex_share=opex,
            cash_trap_dscr=_num(d["cash_trap_dscr"], 1.25, "cash_trap_dscr", where, problems),
            note=d["note"],
        ))
    return specs, extension, problems


def _private(name: str, directory: Path | None) -> Path:
    return (directory or SETTINGS.desk_private_dir) / name


def load_desk_deals(directory: Path | None = None) -> tuple[StructureSpec, ...]:
    """The desk's own deals, or () when there is no deals file. Raises on any problem."""
    path = _private(DEALS_FILE, directory)
    if not path.exists():
        return ()
    specs, _, problems = _parse_deals(path)
    if problems:
        raise DeskInputError("\n".join(problems))
    return tuple(specs)


def desk_extension_risk(directory: Path | None = None) -> dict[str, str]:
    """`extension_risk` per desk deal (deals that leave it blank are omitted)."""
    path = _private(DEALS_FILE, directory)
    if not path.exists():
        return {}
    return _parse_deals(path)[1]


def check_desk_inputs(directory: Path | None = None) -> list[str]:
    """Every problem in the private desk files, plus marks with no matching tranche."""
    from macrobot.synthesis.abf_playbook import load_spreads

    problems: list[str] = []
    deals_path = _private(DEALS_FILE, directory)
    specs: list[StructureSpec] = []
    if deals_path.exists():
        specs, _, problems = _parse_deals(deals_path)
    spreads_path = _private(SPREADS_FILE, directory)
    if spreads_path.exists():
        try:
            marks = load_spreads(spreads_path)
        except (ValueError, KeyError) as exc:
            return [*problems, f"{spreads_path.name}: {exc}"]
        known = {(s.key, t.rating) for s in (*GENERIC_STRUCTURES, *specs) for t in s.tranches}
        for m in marks:
            if (m.structure, m.rating) not in known:
                problems.append(f"{spreads_path.name}: mark {m.structure} {m.rating} has no "
                                "matching tranche in the generic or desk deals")
        for s in specs:
            for t in s.tranches:
                if not any(m.structure == s.key and m.rating == t.rating for m in marks):
                    problems.append(f"{spreads_path.name}: no mark for desk deal "
                                    f"{s.key} {t.rating} (it will not be ranked)")
    elif specs:
        problems.append(f"{spreads_path.name} is missing: desk deals have no marks, "
                        "so none will be ranked")
    return problems
