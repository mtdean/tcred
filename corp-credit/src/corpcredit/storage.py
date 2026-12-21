"""Parquet lake + DuckDB views.

Layout: data/parquet/<table>/source=<source>/<partition>.parquet
Each source owns its partition directory; a (re)load replaces files it writes.
DuckDB views union everything by name, so adding a source never requires a
schema migration. Model outputs land in data/parquet/models/ and get a view each.
"""
from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .paths import DB, PARQUET, RUNS, redact
from .schema import TABLES, conform

log = logging.getLogger(__name__)

DUCK_TYPES = {"string": "VARCHAR", "Float64": "DOUBLE", "datetime64[ns]": "TIMESTAMP", "boolean": "BOOLEAN"}


def partition_dir(table: str, source: str) -> Path:
    return PARQUET / table / f"source={source}"


def write_table(table: str, source: str, df: pd.DataFrame, partition: str = "data") -> Path:
    """Conform df to the canonical schema and write one parquet file for (table, source, partition)."""
    if table not in TABLES:
        raise KeyError(f"unknown table {table}")
    df = conform(df, table)
    df["source"] = source
    pdir = partition_dir(table, source)
    pdir.mkdir(parents=True, exist_ok=True)
    out = pdir / f"{partition}.parquet"
    tmp = out.with_suffix(".parquet.tmp")
    tbl = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(tbl, tmp, compression="zstd", coerce_timestamps="us", allow_truncated_timestamps=True)
    tmp.replace(out)
    log.info("wrote %s rows -> %s", f"{len(df):,}", out.relative_to(PARQUET))
    return out


def write_sql(table: str, source: str, con: duckdb.DuckDBPyConnection, select_sql: str, partition: str = "data") -> Path:
    """Like write_table but lets DuckDB stream a query straight to parquet (for sources too big for pandas)."""
    spec = TABLES[table]
    present = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM ({select_sql}) q").fetchall()}
    exprs = []
    for col, dt in spec.items():
        t = DUCK_TYPES[dt]
        if col == "source":
            exprs.append(f"'{source}'::VARCHAR AS source")
        elif col in present:
            exprs.append(f'TRY_CAST("{col}" AS {t}) AS "{col}"')
        else:
            exprs.append(f'NULL::{t} AS "{col}"')
    pdir = partition_dir(table, source)
    pdir.mkdir(parents=True, exist_ok=True)
    out = pdir / f"{partition}.parquet"
    tmp = out.with_suffix(".parquet.tmp")
    con.execute(f"COPY (SELECT {', '.join(exprs)} FROM ({select_sql}) q) TO '{tmp}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    tmp.replace(out)
    n = pq.read_metadata(out).num_rows
    log.info("wrote %s rows -> %s", f"{n:,}", out.relative_to(PARQUET))
    return out


def clear_source(table: str, source: str) -> None:
    pdir = partition_dir(table, source)
    if pdir.exists():
        shutil.rmtree(pdir)


def list_partitions(table: str, source: str) -> list[Path]:
    pdir = partition_dir(table, source)
    return sorted(pdir.glob("*.parquet")) if pdir.exists() else []


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(DB), read_only=read_only)


def build_views(con: duckdb.DuckDBPyConnection | None = None) -> list[str]:
    """(Re)create one view per canonical table over its parquet files, then derived + model views."""
    own = con is None
    con = con or connect()
    built = []
    for table in TABLES:
        tdir = PARQUET / table
        files = list(tdir.glob("source=*/*.parquet")) if tdir.exists() else []
        if not files:
            con.execute(f"DROP VIEW IF EXISTS {table}")
            continue
        glob = str(tdir / "source=*" / "*.parquet").replace("'", "''")
        src = f"read_parquet('{glob}', hive_partitioning=true, union_by_name=true)"
        present = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
        cols = []
        for col, dt in TABLES[table].items():
            if col == "source":
                cols.append("source::VARCHAR AS source")
            elif col in present:
                cols.append(f'"{col}"')
            else:
                cols.append(f'NULL::{DUCK_TYPES[dt]} AS "{col}"')
        con.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT {', '.join(cols)} FROM {src}")
        built.append(table)
    _build_derived(con, built)
    _build_model_views(con)
    if own:
        con.close()
    return built


def _build_model_views(con) -> None:
    """Views over model outputs in data/parquet/models/<name>.parquet or <name>/*.parquet."""
    mdir = PARQUET / "models"
    if not mdir.exists():
        return
    for f in mdir.glob("*.parquet"):
        con.execute(f"CREATE OR REPLACE VIEW {f.stem} AS SELECT * FROM read_parquet('{f}')")
    for d in (p for p in mdir.iterdir() if p.is_dir() and any(p.glob("*.parquet"))):
        con.execute(f"CREATE OR REPLACE VIEW {d.name} AS SELECT * FROM read_parquet('{d}/*.parquet', union_by_name=true)")


def _build_derived(con, built: list[str]) -> None:
    """Convenience views on top of the canonical tables."""
    if "macro_series" in built:
        con.execute(
            """
            CREATE OR REPLACE VIEW macro_latest AS
            SELECT series_id, source, name, units, frequency, region,
                   arg_max(value, period) AS latest_value, max(period) AS latest_period,
                   min(period) AS first_period, count(*) AS n
            FROM macro_series GROUP BY ALL
            """
        )
    if "loan_observations" in built:
        con.execute(
            """
            CREATE OR REPLACE VIEW fund_holdings_quarterly AS
            SELECT source, date_trunc('quarter', as_of) AS quarter, count(*) AS holdings, count(DISTINCT loan_key) AS loans,
                   count(DISTINCT holder_id) AS holders, sum(par) AS par, sum(fair_value) AS fair_value,
                   100.0 * sum(CASE WHEN status <> 'performing' THEN 1 ELSE 0 END) / count(*) AS stressed_pct_count,
                   100.0 * sum(CASE WHEN status <> 'performing' THEN par ELSE 0 END) / nullif(sum(par), 0) AS stressed_pct_par,
                   100.0 * sum(CASE WHEN pik THEN 1 ELSE 0 END) / count(*) AS pik_pct_count,
                   quantile_cont(price, 0.5) AS median_price, quantile_cont(price, 0.1) AS p10_price,
                   100.0 * sum(CASE WHEN price < 80 THEN 1 ELSE 0 END) / nullif(count(price), 0) AS distressed_pct_lt80,
                   100.0 * sum(CASE WHEN price < 90 THEN 1 ELSE 0 END) / nullif(count(price), 0) AS pct_lt90
            FROM loan_observations WHERE par > 0 GROUP BY ALL ORDER BY 1, 2
            """
        )
        con.execute(
            """
            CREATE OR REPLACE VIEW loan_mark_dispersion AS
            SELECT loan_key, as_of, count(*) AS holders, avg(price) AS mean_price, stddev_samp(price) AS sd_price,
                   min(price) AS min_price, max(price) AS max_price, sum(par) AS par_held
            FROM loan_observations WHERE source = 'nport' AND price IS NOT NULL GROUP BY ALL HAVING count(*) >= 2
            """
        )
        con.execute(
            """
            CREATE OR REPLACE VIEW loan_transitions AS
            WITH o AS (SELECT loan_key, source, holder_id, as_of, status, price,
                              lag(status) OVER (PARTITION BY loan_key, holder_id ORDER BY as_of) AS prev_status,
                              lag(price) OVER (PARTITION BY loan_key, holder_id ORDER BY as_of) AS prev_price,
                              lag(as_of) OVER (PARTITION BY loan_key, holder_id ORDER BY as_of) AS prev_as_of
                       FROM loan_observations)
            SELECT * FROM o WHERE prev_status IS NOT NULL
            """
        )
        con.execute(
            """
            CREATE OR REPLACE VIEW loan_latest AS
            SELECT loan_key, source, holder_id, arg_max(as_of, as_of) AS as_of,
                   arg_max(par, as_of) AS par, arg_max(fair_value, as_of) AS fair_value,
                   arg_max(price, as_of) AS price, arg_max(status, as_of) AS status
            FROM loan_observations WHERE loan_key IS NOT NULL GROUP BY ALL
            """
        )
    if "bank_quarter" in built:
        con.execute(
            """
            CREATE OR REPLACE VIEW bank_ci_quarterly AS
            WITH w AS (
              SELECT bank_id, any_value(bank_name) AS bank_name, period,
                     max(CASE WHEN metric='ci_loans' THEN value END) AS ci_loans,
                     max(CASE WHEN metric='ci_chargeoff_ytd' THEN value END) AS co_ytd,
                     max(CASE WHEN metric='ci_recovery_ytd' THEN value END) AS rec_ytd,
                     max(CASE WHEN metric='ci_net_chargeoff_ytd' THEN value END) AS nco_ytd,
                     max(CASE WHEN metric='ci_pd30_89' THEN value END) AS pd30_89,
                     max(CASE WHEN metric='ci_pd90' THEN value END) AS pd90,
                     max(CASE WHEN metric='ci_nonaccrual' THEN value END) AS nonaccrual,
                     max(CASE WHEN metric='assets' THEN value END) AS assets
              FROM bank_quarter GROUP BY bank_id, period),
            d AS (
              SELECT *, extract(quarter FROM period) AS q,
                     lag(co_ytd)  OVER (PARTITION BY bank_id, extract(year FROM period) ORDER BY period) AS co_prev,
                     lag(rec_ytd) OVER (PARTITION BY bank_id, extract(year FROM period) ORDER BY period) AS rec_prev,
                     lag(nco_ytd) OVER (PARTITION BY bank_id, extract(year FROM period) ORDER BY period) AS nco_prev,
                     lag(ci_loans) OVER (PARTITION BY bank_id ORDER BY period) AS ci_loans_prev
              FROM w)
            SELECT bank_id, bank_name, period, assets, ci_loans,
                   co_ytd  - coalesce(co_prev, 0)  AS ci_chargeoff_q,
                   rec_ytd - coalesce(rec_prev, 0) AS ci_recovery_q,
                   nco_ytd - coalesce(nco_prev, 0) AS ci_net_chargeoff_q,
                   pd30_89, pd90, nonaccrual,
                   4 * (nco_ytd - coalesce(nco_prev, 0)) / nullif((ci_loans + coalesce(ci_loans_prev, ci_loans)) / 2, 0) AS nco_rate_ann,
                   (coalesce(pd30_89,0) + coalesce(pd90,0) + coalesce(nonaccrual,0)) / nullif(ci_loans, 0) AS dq_rate
            FROM d
            """
        )
        con.execute(
            """
            CREATE OR REPLACE VIEW ci_aggregate AS
            SELECT period, count(*) AS banks, sum(ci_loans) AS ci_loans,
                   sum(ci_net_chargeoff_q) AS ci_net_chargeoff_q,
                   100 * 4 * sum(ci_net_chargeoff_q) / nullif(sum(ci_loans), 0) AS nco_rate_ann_pct,
                   100 * (sum(coalesce(pd30_89,0)) + sum(coalesce(pd90,0)) + sum(coalesce(nonaccrual,0))) / nullif(sum(ci_loans), 0) AS dq_rate_pct,
                   100 * sum(coalesce(nonaccrual,0)) / nullif(sum(ci_loans), 0) AS nonaccrual_rate_pct
            FROM bank_ci_quarterly WHERE ci_loans > 0 GROUP BY period ORDER BY period
            """
        )
    if "credit_events" in built and "loans" in built:
        con.execute(
            """
            CREATE OR REPLACE VIEW sba_vintage AS
            SELECT extract(year FROM l.origination_date)::INT AS vintage,
                   coalesce(substr(l.industry_code, 1, 2), 'NA') AS naics2, l.state,
                   count(*) AS loans, sum(l.original_amount) AS approved,
                   sum(CASE WHEN e.event_type = 'charge_off' THEN 1 ELSE 0 END) AS charged_off,
                   sum(CASE WHEN e.event_type = 'charge_off' THEN e.loss_amount ELSE 0 END) AS loss,
                   avg(CASE WHEN e.event_type = 'charge_off' THEN 1 - e.recovery_rate END) AS severity
            FROM loans l LEFT JOIN credit_events e ON e.loan_id = l.loan_id AND e.event_type = 'charge_off'
            WHERE l.source = 'sba' AND l.origination_date IS NOT NULL GROUP BY ALL
            """
        )
        con.execute(
            """
            CREATE OR REPLACE VIEW sba_chargeoffs_monthly AS
            SELECT date_trunc('month', event_date) AS month, count(*) AS charge_offs, sum(loss_amount) AS loss, sum(amount) AS approved_amount
            FROM credit_events WHERE source = 'sba' AND event_type = 'charge_off' AND event_date IS NOT NULL GROUP BY 1 ORDER BY 1
            """
        )
    if "ratings" in built:
        con.execute(
            """
            CREATE OR REPLACE VIEW rating_latest AS
            SELECT obligor_key, agency, source, arg_max(rating, rating_date) AS rating,
                   arg_max(rating_num, rating_date) AS rating_num, max(rating_date) AS rating_date
            FROM ratings WHERE rating_type = 'issuer' GROUP BY ALL
            """
        )


def table_stats() -> pd.DataFrame:
    rows = []
    for table in TABLES:
        tdir = PARQUET / table
        if not tdir.exists():
            continue
        for sdir in sorted(tdir.glob("source=*")):
            files = list(sdir.glob("*.parquet"))
            if not files:
                continue
            n = sum(pq.read_metadata(f).num_rows for f in files)
            size = sum(f.stat().st_size for f in files)
            rows.append({"table": table, "source": sdir.name.split("=", 1)[1], "files": len(files), "rows": n, "mb": round(size / 1e6, 1)})
    return pd.DataFrame(rows)


def log_run(source: str, status: str, **info) -> None:
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": datetime.now(timezone.utc).isoformat(), "source": source, "status": status, **info}
    with RUNS.open("a") as f:
        f.write(redact(json.dumps(rec, default=str)) + "\n")
