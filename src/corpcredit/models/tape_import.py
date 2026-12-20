"""Desk tape import: any CSV / Parquet / Excel export + a JSON SchemaMap -> docs/tape.schema.json JSON.

SchemaMap (JSON):
{
  "columns":    {"loan_id": "Facility ID", "borrower": "Issuer", "par": "Commitment", "spread_bps": "Margin (bps)", ...},   # tape field -> source column
  "constants":  {"segment": "middle_market", "lien": "first", "currency": "USD"},                                       # tape field -> fixed value
  "transforms": {"spread_bps": "x * 100", "par": "x * 1e6", "maturity": "to_date(x, '%m/%d/%Y')"},                         # python expressions on the source column
  "facility_type_map": {"Term Loan": "term_loan", "Revolver": "revolver", "DDTL": "ddtl"},                                # source value -> tape enum
  "lien_map": {"1L": "first", "2L": "second"},
  "financials": {"ebitda": "LTM EBITDA", "total_debt": "Total Debt", "interest_expense": "Interest", "revenue": "Revenue"},
  "overrides":  {"price": "Mark"},
  "as_of": "2026-11-30", "book": "hold_to_maturity",
  "filter": "Status == 'Active'"                                                                                        # optional pandas query
}
Unmapped optional fields are left out; required fields missing from the map raise. Never commit a tape; `config/` is for maps.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .tape import FACILITY_TYPES, LIENS, REQUIRED, tape_from_dict


def _read(path: Path, sheet: str | None = None) -> pd.DataFrame:
    suf = path.suffix.lower()
    if suf in (".csv", ".txt"):
        return pd.read_csv(path, dtype=str, low_memory=False)
    if suf in (".parquet", ".pq"):
        return pd.read_parquet(path)
    if suf in (".xlsx", ".xlsm", ".xls"):
        return pd.read_excel(path, sheet_name=sheet or 0, dtype=str, engine="openpyxl" if suf != ".xls" else None)
    raise ValueError(f"unsupported tape file type {suf}")


def _apply(expr: str, x: pd.Series) -> pd.Series:
    env = {"x": x, "np": np, "pd": pd,
           "to_date": lambda s, fmt=None: pd.to_datetime(s, format=fmt, errors="coerce"),
           "num": lambda s: pd.to_numeric(pd.Series(s).astype(str).str.replace(r"[,$%\s]", "", regex=True), errors="coerce")}
    out = eval(expr, {"__builtins__": {}}, env)  # noqa: S307 - desk-authored map, not user input from the web
    return pd.Series(out, index=x.index) if not isinstance(out, pd.Series) else out


def build_tape(source: Path, schema_map: Path, sheet: str | None = None) -> dict:
    m = json.loads(Path(schema_map).read_text())
    df = _read(Path(source), sheet)
    df.columns = [str(c).strip() for c in df.columns]
    if m.get("filter"):
        df = df.query(m["filter"])
    cols, consts, tr = m.get("columns", {}), m.get("constants", {}), m.get("transforms", {})
    missing = [f for f in REQUIRED if f not in cols and f not in consts]
    if missing:
        raise ValueError(f"schema map lacks required tape fields: {missing}")
    out = pd.DataFrame(index=df.index)
    for field, col in cols.items():
        if col not in df.columns:
            raise ValueError(f"source column {col!r} (for {field}) not in file; have {list(df.columns)[:25]}")
        x = df[col]
        out[field] = _apply(tr[field], x) if field in tr else x
    for field, val in consts.items():
        out[field] = val
    numeric = ["par", "funded", "spread_bps", "floor_bps", "coupon_fixed", "pik_bps", "oid_points", "upfront_fee_bps", "undrawn_fee_bps", "amortization_pct_pa", "non_call_months"]
    for f in numeric:
        if f in out and f not in tr:
            out[f] = pd.to_numeric(out[f].astype(str).str.replace(r"[,$%\s]", "", regex=True), errors="coerce")
    if "call_premium_points" in out and "call_premium_points" not in tr:
        out["call_premium_points"] = pd.to_numeric(out["call_premium_points"], errors="coerce")
    if "covenant_lite" in out and "covenant_lite" not in tr:   # true / false / yes / no / 1 / 0 / blank
        out["covenant_lite"] = out["covenant_lite"].map(lambda v: str(v).strip().lower() in ("true", "1", "yes", "y", "t"))
    for f in ("maturity", "origination"):
        if f in out and f not in tr:
            out[f] = pd.to_datetime(out[f], errors="coerce")
    if "facility_type_map" in m and "facility_type" in out:
        out["facility_type"] = out["facility_type"].map(lambda v: m["facility_type_map"].get(str(v).strip(), str(v).strip().lower().replace(" ", "_")))
    if "lien_map" in m and "lien" in out:
        out["lien"] = out["lien"].map(lambda v: m["lien_map"].get(str(v).strip(), str(v).strip().lower()))
    bad_ft = sorted(set(out.get("facility_type", pd.Series(dtype=str)).dropna()) - FACILITY_TYPES)
    bad_lien = sorted(set(out.get("lien", pd.Series(dtype=str)).dropna()) - LIENS)
    if bad_ft or bad_lien:
        raise ValueError(f"unmapped values: facility_type {bad_ft} lien {bad_lien}; extend facility_type_map / lien_map")
    fin_cols, ov_cols = m.get("financials", {}), m.get("overrides", {})
    loans = []
    for i, r in out.iterrows():
        ln = {k: (None if (isinstance(v, float) and np.isnan(v)) or v is pd.NaT or (isinstance(v, str) and v.strip() == "") else v) for k, v in r.items()}
        for k in ("maturity", "origination"):
            if ln.get(k) is not None and hasattr(ln[k], "strftime"):
                ln[k] = ln[k].strftime("%Y-%m-%d")
        ln = {k: v for k, v in ln.items() if v is not None}
        fin = {k: pd.to_numeric(str(df.loc[i, c]).replace(",", "").replace("$", ""), errors="coerce") for k, c in fin_cols.items() if c in df.columns}
        fin = {k: float(v) for k, v in fin.items() if pd.notna(v)}
        if fin:
            ln["financials"] = fin
        ov = {k: pd.to_numeric(str(df.loc[i, c]).replace(",", ""), errors="coerce") for k, c in ov_cols.items() if c in df.columns}
        ov = {k: float(v) for k, v in ov.items() if pd.notna(v)}
        if ov:
            ln["overrides"] = ov
        loans.append(ln)
    doc = {"as_of": m.get("as_of", pd.Timestamp.today().strftime("%Y-%m-%d")), "book": m.get("book", "hold_to_maturity"), "currency": m.get("currency", "USD"),
           "meta": {"source_file": str(source), "schema_map": str(schema_map), "rows": int(len(df))}, "loans": loans}
    tape_from_dict(doc)  # validate
    return doc
