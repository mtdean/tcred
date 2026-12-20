#!/bin/zsh
# Data snapshot for moving corp-credit to another machine (docs/WORK_COMPUTER.md).
#   zsh scripts/snapshot.sh full  /Volumes/USB      # all of data/ (~21 GB): the safe choice
#   zsh scripts/snapshot.sh core  ~/Desktop         # parquet + manifests + irreplaceable raw archives (~0.8 GB)
# Writes corpcredit-data-<mode>-<date>.tar.gz, a .sha256 next to it, and a row-count listing (status) to compare after restore.
# Never includes .env (copy keys by hand) or data/watchlist.csv (desk names; copy deliberately if wanted).
# Restore: cd corp-credit && tar xzf <file> && shasum -a 256 -c <file>.sha256 (run where the tarball is) && .venv/bin/corpcredit build-db
#
# CORE caveat: raw downloads are skipped only when the raw file exists, and several transforms rebuild parquet from the raw files
# present. After a core restore, the first `corpcredit update` re-downloads ~20 GB of raw history (N-PORT 11 GB) — let it finish
# before trusting the warehouse, and never run `update --transform-only` on a core restore. The daily ETF / CLO holdings archive and
# the CourtListener case pulls cannot be re-downloaded, so both modes carry them.
set -eu
MODE=${1:-}; DEST=${2:-}
[[ "$MODE" == "full" || "$MODE" == "core" ]] && [[ -n "$DEST" ]] || { echo "usage: zsh scripts/snapshot.sh full|core <dest dir>"; exit 2; }
cd "$(dirname "$0")/.."
OUT="$DEST/corpcredit-data-$MODE-$(date +%Y%m%d).tar.gz"
mkdir -p "$DEST"
.venv/bin/corpcredit status > "$DEST/corpcredit-status-$(date +%Y%m%d).txt" 2>&1 || true
if [[ "$MODE" == "full" ]]; then
  tar czf "$OUT" --exclude='*.lock' --exclude='data/watchlist.csv' --exclude='data/tmp' data
else
  tar czf "$OUT" --exclude='*.lock' data/parquet data/manifest.json data/runs.jsonl data/dashboard_export \
      $( [[ -f data/courtlistener_budget.json ]] && echo data/courtlistener_budget.json ) \
      data/raw/etf_holdings data/raw/courtlistener_cases
fi
( cd "$DEST" && shasum -a 256 "$(basename "$OUT")" > "$(basename "$OUT").sha256" )
ls -lh "$OUT"; echo "sha256: $OUT.sha256"; echo "row counts: $DEST/corpcredit-status-$(date +%Y%m%d).txt"
