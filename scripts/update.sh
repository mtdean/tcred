#!/bin/zsh
# Daily incremental update: fetch + transform every active source, rebuild DuckDB views, archive today's ETF holdings.
set -u
cd "$(dirname "$0")/.." || exit 1
ulimit -n 65536 2>/dev/null
mkdir -p logs
LOG="logs/update-$(date +%Y%m%d-%H%M%S).log"
.venv/bin/corpcredit update >> "$LOG" 2>&1
STATUS=$?
.venv/bin/corpcredit status >> "$LOG" 2>&1
find logs -name 'update-*.log' -mtime +30 -delete
exit $STATUS
