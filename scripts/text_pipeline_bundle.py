#!/usr/bin/env python
"""Move the text pipeline's caches and the FinBERT model to another machine.

Everything here is public data (Fed and SEC text) or an open model (FinBERT,
Apache-2.0), but downloading it again takes about 3 hours and needs Hugging Face
access. The bundle lets a work machine skip that.

    # on this machine
    python scripts/text_pipeline_bundle.py export      # → dist/text_pipeline_bundle_<date>.tar.gz
    python scripts/text_pipeline_bundle.py export --no-model # caches only (~150 MB)

    # on the work machine, from the repo root
    python scripts/text_pipeline_bundle.py import dist/text_pipeline_bundle_<date>.tar.gz
    #   → unpacks into data/cache/ and models/finbert/, prints the .env line to add

What goes in (see docs/TEXT_PIPELINE.md §5):
  data/cache/beigebook/       Beige Book text, 2001+
  data/cache/fomc/            FOMC statements, minutes, press conferences
  data/cache/fed_speeches/    Board speeches
  data/cache/edgar_earnings/  earnings press releases + SEC filing lists
  data/cache/text_scores/     FinBERT sentence scores (finbert_<rev>.parquet). The LLM caches
                              (llm_*.parquet) are left out unless --with-llm.
  models/finbert/             the pinned FinBERT snapshot (unless --no-model)

Nothing private: no .env, no data/desk/private, no forecast store.
"""
from __future__ import annotations

import argparse
import sys
import tarfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE_DIRS = ("beigebook", "fomc", "fed_speeches", "edgar_earnings", "text_scores")


def _finbert_snapshot() -> Path | None:
    from macrobot.text.scoring import FINBERT_MODEL, FINBERT_REVISION

    try:
        from huggingface_hub import snapshot_download

        return Path(snapshot_download(FINBERT_MODEL, revision=FINBERT_REVISION,
                                      local_files_only=True))
    except Exception:  # noqa: BLE001 — not downloaded here
        return None


def export(out: Path | None, with_model: bool, with_llm: bool) -> int:
    out = out or REPO / "dist" / f"text_pipeline_bundle_{date.today():%Y%m%d}.tar.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = REPO / "data" / "cache"
    n = 0
    with tarfile.open(out, "w:gz") as tar:
        for d in CACHE_DIRS:
            src = cache / d
            if not src.exists():
                print(f"  skip {src} (missing)")
                continue
            for f in sorted(src.rglob("*")):
                if f.is_file() and (with_llm or not f.name.startswith("llm_")):
                    tar.add(f, arcname=str(f.relative_to(REPO)))
                    n += 1
        if with_model:
            snap = _finbert_snapshot()
            if snap is None:
                print("  FinBERT is not in the local Hugging Face cache; run the pipeline once "
                      "or pass --no-model.")
                return 1
            for f in sorted(snap.iterdir()):
                # Resolve the cache's symlinks so the bundle holds real files.
                tar.add(f.resolve(), arcname=f"models/finbert/{f.name}")
                n += 1
    print(f"Wrote {out} ({n} files, {out.stat().st_size / 1e6:.0f} MB)")
    return 0


def import_(bundle: Path) -> int:
    with tarfile.open(bundle, "r:gz") as tar:
        members = [m for m in tar.getmembers()
                   if m.isfile() and (m.name.startswith("data/cache/")
                                      or m.name.startswith("models/finbert/"))
                   and ".." not in Path(m.name).parts]
        tar.extractall(REPO, members=members, filter="data")
    has_model = any(m.name.startswith("models/finbert/") for m in members)
    print(f"Unpacked {len(members)} files into {REPO}")
    if has_model:
        print("\nAdd to .env (or export in your shell):")
        print(f"  MACROBOT_FINBERT_PATH={REPO / 'models' / 'finbert'}")
    print("\nThen check the setup:  python scripts/text_pipeline_check.py")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="write a bundle from this machine")
    e.add_argument("--out", type=Path)
    e.add_argument("--no-model", action="store_true", help="leave FinBERT out")
    e.add_argument("--with-llm", action="store_true", help="include cached Haiku reads")
    i = sub.add_parser("import", help="unpack a bundle into this repo")
    i.add_argument("bundle", type=Path)
    a = ap.parse_args()
    if a.cmd == "export":
        return export(a.out, not a.no_model, a.with_llm)
    return import_(a.bundle)


if __name__ == "__main__":
    sys.exit(main())
