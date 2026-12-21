"""`corpcredit doctor`: is this install ready to run? Built for the move to the work computer (docs/WORK_COMPUTER.md).

Checks, each PASS / WARN / FAIL with a fix:
  python + packages     Python ≥ 3.11; duckdb, pandas, pyarrow, scipy, requests, openpyxl importable.
  keys                  FRED_API_KEY, SEC_USER_AGENT (or EDGAR_USER_AGENT), COURTLISTENER_TOKEN present (values never printed). The
                        SEC user agent must contain an e-mail-like contact (SEC blocks generic agents).
  proxy                 HTTP(S)_PROXY / REQUESTS_CA_BUNDLE / SSL_CERT_FILE as set — corporate networks often need these.
  network               HEAD/GET each host the sources use (SEC, EFTS, FRED, Fed, FDIC, CourtListener, FJC, Treasury, CDFI, Census,
                        SBA, CT open data, GitHub raw, Egan-Jones, ETF issuers) with a short timeout. Blocked hosts = sources that
                        will fail; ask IT to allow them or run those sources elsewhere.
  data                  warehouse views present, rows per table, the irreplaceable raw archives (etf_holdings daily snapshots,
                        courtlistener_cases API pulls) present, last successful run per source from data/runs.jsonl.
  schedule              launchd job installed (macOS) and the last daily log.
  links                 situation monitor (TCRED) export written; data/watchlist.csv present.
"""
from __future__ import annotations

import importlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timedelta

from .paths import DATA, ROOT

HOSTS = ["https://www.sec.gov/", "https://efts.sec.gov/LATEST/search-index?q=%22credit%20agreement%22&forms=8-K", "https://data.sec.gov/",
         "https://api.stlouisfed.org/", "https://www.federalreserve.gov/", "https://api.fdic.gov/", "https://www.courtlistener.com/api/rest/v4/",
         "https://www.fjc.gov/", "https://home.treasury.gov/", "https://www.cdfifund.gov/", "https://www2.census.gov/", "https://data.sba.gov/",
         "https://data.ct.gov/", "https://raw.githubusercontent.com/", "https://17g7-xbrl.egan-jones.com/", "https://www.ssga.com/",
         "https://www.ftportfolios.com/", "https://www.occ.gov/"]
IRREPLACEABLE = {"etf_holdings": "daily ETF / CLO holdings snapshots — issuers only publish today's file",
                 "courtlistener_cases": "CourtListener API pulls — rebuilding costs weeks of the 125-requests/day budget"}


def _row(status: str, check: str, detail: str = "", fix: str = "") -> dict:
    return {"status": status, "check": check, "detail": detail, "fix": fix}


def run(network: bool = True) -> list[dict]:
    out = []
    v = sys.version_info
    out.append(_row("PASS" if v >= (3, 11) else "FAIL", "python", f"{platform.python_version()} at {sys.executable}", "use Python 3.11+"))
    for pkg in ("duckdb", "pandas", "pyarrow", "scipy", "requests", "openpyxl"):
        try:
            m = importlib.import_module(pkg)
            out.append(_row("PASS", f"package {pkg}", getattr(m, "__version__", "")))
        except Exception as e:
            out.append(_row("FAIL", f"package {pkg}", str(e)[:80], ".venv/bin/pip install -e '.[dev]'"))
    # keys (values never printed)
    for k, need in (("FRED_API_KEY", "fred"), ("COURTLISTENER_TOKEN", "courtlistener_cases")):
        out.append(_row("PASS" if os.environ.get(k) else "WARN", f"key {k}", "set" if os.environ.get(k) else f"missing — {need} will skip or fail",
                        f"add {k}= to .env (copy by hand; never commit it)"))
    ua = os.environ.get("SEC_USER_AGENT") or os.environ.get("EDGAR_USER_AGENT") or ""
    out.append(_row("PASS" if re.search(r"\S+@\S+\.\S+", ua) else "FAIL", "key SEC_USER_AGENT", "set with a contact" if ua else "missing",
                    "SEC_USER_AGENT='Firm Name research contact@firm.com' in .env (SEC rejects generic agents)"))
    proxies = {k: bool(os.environ.get(k)) for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE")}
    out.append(_row("PASS", "proxy / CA settings", ", ".join(k for k, on in proxies.items() if on) or "none set",
                    "behind a corporate proxy: set HTTPS_PROXY and REQUESTS_CA_BUNDLE (the firm's root CA) in the shell profile"))
    if network:
        import requests
        hdr = {"User-Agent": ua or "corpcredit-doctor"}
        for url in HOSTS:
            host = url.split("/")[2]
            try:
                r = requests.get(url, headers=hdr, timeout=8, stream=True)
                ok = r.status_code < 500 and r.status_code not in (403, 407)
                out.append(_row("PASS" if ok else "WARN", f"network {host}", f"HTTP {r.status_code}",
                                "403 from sec.gov usually means the User-Agent; 407 means the proxy needs credentials" if not ok else ""))
                r.close()
            except requests.exceptions.SSLError as e:
                out.append(_row("FAIL", f"network {host}", "TLS error: " + str(e)[:60], "set REQUESTS_CA_BUNDLE to the firm's CA bundle"))
            except Exception as e:
                out.append(_row("FAIL", f"network {host}", type(e).__name__ + ": " + str(e)[:60], "blocked? ask IT to allow the host, or set HTTPS_PROXY"))
    # data
    try:
        from . import storage
        from .schema import TABLES
        con = storage.connect(read_only=True)
        present = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
        for t in TABLES:
            if t in present:
                n = con.execute(f"select count(*) from {t}").fetchone()[0]
                out.append(_row("PASS" if n else "WARN", f"table {t}", f"{n:,} rows"))
            else:
                out.append(_row("WARN", f"table {t}", "no view", "corpcredit update (or copy data/ from the old machine), then corpcredit build-db"))
        for v_ in ("entity_xref", "systematic_factor"):
            out.append(_row("PASS" if v_ in present else "WARN", f"model view {v_}", "", f"corpcredit {'entities' if v_ == 'entity_xref' else 'nowcast'}"))
        con.close()
    except Exception as e:
        out.append(_row("FAIL", "warehouse", str(e)[:100], "corpcredit build-db"))
    for src, why in IRREPLACEABLE.items():
        d = DATA / "raw" / src
        n = sum(1 for _ in d.rglob("*") if _.is_file()) if d.exists() else 0
        out.append(_row("PASS" if n else "WARN", f"archive raw/{src}", f"{n} files" if n else f"missing — {why}",
                        "copy data/raw/" + src + " from the old machine BEFORE the first `corpcredit update` (scripts/snapshot.sh)"))
    runs = DATA / "runs.jsonl"
    if runs.exists():
        last = {}
        for line in runs.read_text().splitlines()[-5000:]:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("status") in ("updated", "unchanged", "fetched", "ok") and r.get("source"):
                last[r["source"]] = r.get("finished") or r.get("ts") or r.get("at")
        stale = [s for s, t in last.items() if t and str(t)[:10] < str((datetime.now() - timedelta(days=40)).date())]
        out.append(_row("PASS" if not stale else "WARN", "source freshness", f"{len(last)} sources with a successful run; stale > 40 days: {', '.join(stale[:10]) or 'none'}",
                        "corpcredit update <source>"))
    # schedule
    if platform.system() == "Darwin":
        try:
            lj = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=10).stdout
            ok = "com.corpcredit.update" in lj
        except Exception:
            ok = False
        out.append(_row("PASS" if ok else "WARN", "daily job (launchd)", "installed" if ok else "not installed", "zsh scripts/install_launchd.sh"))
    logs = sorted((ROOT / "logs").glob("update-*.log")) if (ROOT / "logs").exists() else []
    out.append(_row("PASS" if logs else "WARN", "daily log", logs[-1].name if logs else "none yet", "check logs/update-*.log after the first 02:30 run"))
    exp = DATA / "dashboard_export" / "tcred_series.json"
    out.append(_row("PASS" if exp.exists() else "WARN", "TCRED export", str(exp.relative_to(ROOT)) if exp.exists() else "missing",
                    "corpcredit export-tcred; copy tcred-data/plugins/corpcredit.py into TCRED's data service; set CORPCREDIT_EXPORT if not sibling repos"))
    out.append(_row("PASS" if (DATA / "watchlist.csv").exists() else "WARN", "watchlist", "data/watchlist.csv" if (DATA / "watchlist.csv").exists() else "missing",
                    "create data/watchlist.csv (format: examples/watchlist_example.csv)"))
    return out


def format_text(rows: list[dict]) -> str:
    L = []
    for r in rows:
        L.append(f"[{r['status']}] {r['check']:<36} {r['detail']}" + (f"\n        fix: {r['fix']}" if r["status"] != "PASS" and r["fix"] else ""))
    n = {s: sum(1 for r in rows if r["status"] == s) for s in ("PASS", "WARN", "FAIL")}
    L.append(f"\n{n['PASS']} pass, {n['WARN']} warn, {n['FAIL']} fail")
    return "\n".join(L)
