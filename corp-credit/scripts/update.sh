#!/bin/zsh
# Scheduled update (launchd, daily 02:30). Daily: sources that must be captured every day or are cheap (ETF holdings are not
# archived by anyone else, so a missed day is lost). On the 5th of the month, or with `all`: every active source.
# Then rebuild DuckDB views and export the dashboard datasets.   usage: scripts/update.sh [daily|all]
set -u
cd "$(dirname "$0")/.." || exit 1
ulimit -n 65536 2>/dev/null
mkdir -p logs
MODE="${1:-daily}"
[[ "$(date +%d)" == "05" ]] && MODE=all
DAILY=(etf_holdings fred edgar_events warn courtlistener_cases)
LOG="logs/update-$(date +%Y%m%d-%H%M%S)-$MODE.log"
if [[ "$MODE" == all ]]; then
  .venv/bin/corpcredit update >> "$LOG" 2>&1
else
  .venv/bin/corpcredit update "${DAILY[@]}" >> "$LOG" 2>&1
fi
STATUS=$?
.venv/bin/corpcredit build-db >> "$LOG" 2>&1
.venv/bin/corpcredit export-dashboard >> "$LOG" 2>&1 || echo "export-dashboard failed" >> "$LOG"
.venv/bin/corpcredit export-tcred >> "$LOG" 2>&1 || echo "export-tcred failed" >> "$LOG"            # situation monitor (TCRED) plugin input
.venv/bin/corpcredit data-dictionary >> "$LOG" 2>&1 || echo "data-dictionary failed" >> "$LOG"      # docs/data_dictionary.md
.venv/bin/corpcredit source-reference >> "$LOG" 2>&1 || echo "source-reference failed" >> "$LOG"    # docs/source_reference.md
.venv/bin/corpcredit entities >> "$LOG" 2>&1 || echo "entities failed" >> "$LOG"                    # entity_xref (lookup / watchlist)
[ -f data/watchlist.csv ] && { .venv/bin/corpcredit watchlist >> "$LOG" 2>&1 || echo "watchlist failed" >> "$LOG"; }   # desk names -> data/dashboard_export/watchlist.json
.venv/bin/corpcredit pik >> "$LOG" 2>&1 || echo "pik failed" >> "$LOG"                              # data/parquet/models/pik_study.json
.venv/bin/corpcredit backtest >> "$LOG" 2>&1 || echo "backtest failed" >> "$LOG"                    # docs/backtest.md
.venv/bin/corpcredit priors >> "$LOG" 2>&1 || echo "priors failed" >> "$LOG"                        # docs/priors_evidence.md
.venv/bin/corpcredit macro-scenarios >> "$LOG" 2>&1 || echo "macro-scenarios skipped (no macrobot file?)" >> "$LOG"   # data/scenarios/ from macrobot
.venv/bin/corpcredit status >> "$LOG" 2>&1
find logs -name 'update-*.log' -mtime +60 -delete
exit $STATUS
