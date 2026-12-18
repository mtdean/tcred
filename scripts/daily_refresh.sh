#!/bin/zsh
# Daily refresh: run all live models, append vintage-stamped forecasts to the
# store, then rebuild the TCRED hand-off bundle (data/forecasts/tcred_*.json|csv).
# TCRED reads the bundle in place, so the dashboard is current once this exits 0.
#
# Scheduled by launchd: scripts/launchd/com.macrobot.daily-refresh.plist
# (install: scripts/launchd/install.sh). Safe to run by hand:
#     scripts/daily_refresh.sh
#
# Logs: logs/refresh_<YYYYMMDD>.log (one per day, appended; older than 30 days pruned).
set -u
REPO="${0:A:h:h}"
cd "$REPO" || exit 1

mkdir -p logs
LOG="logs/refresh_$(date +%Y%m%d).log"
exec >>"$LOG" 2>&1
echo "=== refresh start $(date '+%Y-%m-%d %H:%M:%S %Z') ==="

# FRED_API_KEY / EDGAR_USER_AGENT live in .env (git-ignored); never echo them.
if [[ -f .env ]]; then
  set -a; source .env; set +a
fi
PY="$REPO/.venv/bin/python"

"$PY" scripts/update_forecasts.py
upd=$?
echo "--- update_forecasts exit=$upd"

# Score stored forecasts whose outcomes have since been published (feeds the
# bundle's live_skill block). A failure here must not block the bundle.
"$PY" scripts/score_live.py
echo "--- score_live exit=$?"
"$PY" scripts/sw_decomposition.py
echo "--- sw_decomposition exit=$?"

# Rebuild the bundle even if some models were skipped (exit 1 only means no model ran).
if [[ $upd -eq 0 ]]; then
  "$PY" scripts/run_synthesis.py
  syn=$?
  echo "--- run_synthesis exit=$syn"
else
  syn=$upd
  echo "--- run_synthesis skipped: no model ran"
fi

find logs -name 'refresh_*.log' -mtime +30 -delete 2>/dev/null
echo "=== refresh end $(date '+%Y-%m-%d %H:%M:%S %Z') status=$syn ==="
exit $syn
