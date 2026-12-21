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

# Keys: ~/.config/tcred/shared.env (loaded by `import macrobot`); .env (git-ignored) holds
# macrobot-only settings and overrides, and is exported here so shell steps see them too. Never echo them.
if [[ -f .env ]]; then
  set -a; source .env; set +a
fi
PY="$REPO/.venv/bin/python"

# International credit cycles (docs/INTERNATIONAL.md). Runs before update_forecasts so the
# registered global_credit_cycle model reads today's LP loss pressure. Sources re-download only
# when their 7-day cache expires. Each step is non-blocking: a failure here must not stop the
# rest of the refresh. Rewrites docs/international_*.md, panel_local_projections.md,
# global_local_factors.md and crisis_logit.md (generated, dated).
for step in "update_intl.py --modeling" "run_panel_lp.py" "run_global_local.py" \
            "run_crisis_logit.py" "run_financial_cycle.py" "validate_intl.py"; do
  "$PY" scripts/${=step} >/dev/null
  echo "--- intl ${step%% *} exit=$?"
done

"$PY" scripts/update_forecasts.py
upd=$?
echo "--- update_forecasts exit=$upd"

# Score stored forecasts whose outcomes have since been published (feeds the
# bundle's live_skill block). A failure here must not block the bundle.
"$PY" scripts/score_live.py
echo "--- score_live exit=$?"
"$PY" scripts/sw_decomposition.py
echo "--- sw_decomposition exit=$?"

# Macro scenario paths for corp-credit's loss engine (file hand-off; corp-credit imports it with
# `corpcredit macro-scenarios`).
"$PY" scripts/export_scenarios_for_corpcredit.py >/dev/null
echo "--- scenario_export exit=$?"

# World credit view: joins the four international models' fresh artifacts (synthesis only).
"$PY" scripts/run_world_view.py >/dev/null
echo "--- world_view exit=$?"

# Cycle triggers: what would move each country to its next phase (synthesis on the
# international models; rewrites docs/cycle_triggers.md). Non-blocking.
"$PY" scripts/run_cycle_triggers.py >/dev/null
echo "--- cycle_triggers exit=$?"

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
