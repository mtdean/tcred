#!/usr/bin/env python
"""Check that this machine can run the text pipeline. Read-only; safe to run anywhere.

    python scripts/text_pipeline_check.py            # everything, including network
    python scripts/text_pipeline_check.py --offline  # skip the network probes

Prints one line per check (OK / WARN / FAIL) and what to do about anything
that is not OK. Exit code 1 if any FAIL. See docs/TEXT_PIPELINE.md §4.

Checks, in order:
  1. Python ≥ 3.11 and the packages: core + the [text] extra (torch, transformers,
     anthropic, pypdf)
  2. Environment: FRED_API_KEY, EDGAR_USER_AGENT (needed); ANTHROPIC_API_KEY and
     MACROBOT_LLM (optional: the Haiku layer); MACROBOT_FINBERT_PATH (optional: offline model)
  3. FinBERT loads (local path or Hugging Face) and scores two sentences the right way round
  4. Caches present, with document counts per source
  5. Network reach: federalreserve.gov, sec.gov / data.sec.gov, huggingface.co,
     api.anthropic.com (only when the LLM layer is on)
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STATUS: list[str] = []


def report(level: str, what: str, fix: str = "") -> None:
    STATUS.append(level)
    line = f"[{level:4s}] {what}"
    if fix and level != "OK":
        line += f"\n         → {fix}"
    print(line)


def load_env() -> None:
    """Read .env without printing it (same convention as daily_refresh.sh)."""
    p = REPO / ".env"
    if not p.exists():
        return
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def check_python() -> None:
    ok = sys.version_info >= (3, 11)
    report("OK" if ok else "FAIL", f"Python {sys.version.split()[0]}", "use Python 3.11 or later")
    for mod, extra in (("numpy", ""), ("pandas", ""), ("pyarrow", ""), ("requests", ""),
                       ("pypdf", "pip install pypdf"), ("torch", "pip install -e '.[text]'"),
                       ("transformers", "pip install -e '.[text]'"),
                       ("anthropic", "pip install -e '.[text]' (only for the Haiku layer)")):
        try:
            m = importlib.import_module(mod)
            report("OK", f"{mod} {getattr(m, '__version__', '')}")
        except ImportError:
            level = "WARN" if mod == "anthropic" else "FAIL"
            report(level, f"{mod} not installed", extra or "pip install -e '.[dev]'")


def check_env() -> None:
    for k, fix in (("FRED_API_KEY", "free key from fred.stlouisfed.org; put it in .env"),
                   ("EDGAR_USER_AGENT", "SEC needs a contact User-Agent, e.g. "
                                        "'yourfirm research you@yourfirm.com'; put it in .env")):
        report("OK" if os.getenv(k) else "FAIL", f"{k} {'set' if os.getenv(k) else 'missing'}",
               fix)
    from macrobot.text.llm import llm_enabled

    if llm_enabled():
        report("OK", "Haiku layer ON (ANTHROPIC_API_KEY set, MACROBOT_LLM not 'off')")
    else:
        why = ("MACROBOT_LLM=off" if os.getenv("MACROBOT_LLM", "").lower() == "off"
               else "ANTHROPIC_API_KEY not set")
        report("OK", f"Haiku layer OFF ({why}); models run on FinBERT and dictionaries only")
    p = os.getenv("MACROBOT_FINBERT_PATH")
    if p:
        ok = (Path(p) / "config.json").exists() and any(Path(p).glob("*.safetensors"))
        report("OK" if ok else "FAIL", f"MACROBOT_FINBERT_PATH={p}",
               "folder must hold config.json, model.safetensors and the tokenizer files "
               "(scripts/text_pipeline_bundle.py import writes it)")


def check_finbert() -> None:
    try:
        from macrobot.text.scoring import FinbertScorer

        p = FinbertScorer().score(["Loan delinquencies rose sharply and credit quality "
                                   "deteriorated.", "Sales grew strongly and hiring improved."])
        ok = p[0, 1] > p[0, 0] and p[1, 0] > p[1, 1]
        report("OK" if ok else "FAIL", f"FinBERT scores (neg {p[0, 1]:.2f}, pos {p[1, 0]:.2f})",
               "model loaded but scores look wrong; check MACROBOT_FINBERT_PATH is the pinned "
               "revision")
    except Exception as exc:  # noqa: BLE001
        report("FAIL", f"FinBERT did not load: {type(exc).__name__}: {str(exc)[:120]}",
               "no Hugging Face access? import the bundle and set MACROBOT_FINBERT_PATH")


def check_caches() -> None:
    cache = REPO / "data" / "cache"
    for d, pat, note in (("beigebook", "*.txt", "Beige Book reports"),
                         ("fomc", "*_*.txt", "FOMC documents"),
                         ("fed_speeches", "*_*.txt", "Board speeches"),
                         ("edgar_earnings", "*_*_*.txt", "earnings releases"),
                         ("text_scores", "finbert_*.parquet", "FinBERT score caches")):
        n = len(list((cache / d).glob(pat))) if (cache / d).exists() else 0
        report("OK" if n else "WARN", f"cache {d}: {n} {note}",
               "first run downloads it (slow), or import a bundle")


def check_network() -> None:
    import requests

    ua = {"User-Agent": os.getenv("EDGAR_USER_AGENT") or "macrobot text pipeline check"}
    targets = [("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "Fed site"),
               ("https://data.sec.gov/submissions/CIK0000019617.json", "SEC data API"),
               ("https://huggingface.co/api/models/ProsusAI/finbert", "Hugging Face")]
    from macrobot.text.llm import llm_enabled

    if llm_enabled():
        targets.append(("https://api.anthropic.com", "Anthropic API"))
    for url, name in targets:
        try:
            r = requests.get(url, headers=ua, timeout=20)
            ok = r.status_code < 500 and r.status_code not in (403, 407)
            report("OK" if ok else "WARN", f"{name} reachable (HTTP {r.status_code})",
                   "blocked by a proxy? set HTTPS_PROXY, or use the bundle for cached data")
        except Exception as exc:  # noqa: BLE001
            level = "WARN" if name in ("Hugging Face", "Anthropic API") else "FAIL"
            report(level, f"{name} unreachable: {type(exc).__name__}",
                   "set HTTPS_PROXY / REQUESTS_CA_BUNDLE for a corporate proxy, or work from "
                   "the bundle's caches with refresh off")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="skip network probes")
    a = ap.parse_args()
    sys.path.insert(0, str(REPO / "src"))
    load_env()
    print("== 1. Python and packages")
    check_python()
    print("== 2. Environment")
    check_env()
    print("== 3. FinBERT")
    check_finbert()
    print("== 4. Caches")
    check_caches()
    if not a.offline:
        print("== 5. Network")
        check_network()
    fails, warns = STATUS.count("FAIL"), STATUS.count("WARN")
    print(f"\n{len(STATUS)} checks: {fails} FAIL, {warns} WARN")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
