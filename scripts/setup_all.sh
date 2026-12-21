#!/bin/bash
# Set up every project in the monorepo (or the ones named): its own venv, its dependencies, and the
# shared handoffs package installed editable. Safe to re-run.
#
#   scripts/setup_all.sh                       # all projects
#   scripts/setup_all.sh macrobot corp-credit  # just these
#
# The situation monitor has its own fuller setup (.env prompts, frontend build, DB, service):
# this script runs it with --no-prompt; run situation-monitor/scripts/setup.sh yourself for the rest.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
PROJECTS=("$@")
[ ${#PROJECTS[@]} -eq 0 ] && PROJECTS=(tcred-data situation-monitor macrobot corp-credit oil-and-gas)

"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'

for p in "${PROJECTS[@]}"; do
  echo "── $p"
  case "$p" in
    situation-monitor)
      "$ROOT/situation-monitor/scripts/setup.sh" --no-prompt --dev
      ;;
    tcred-data|macrobot|corp-credit|oil-and-gas)
      venv="$ROOT/$p/.venv"
      [ -x "$venv/bin/python" ] || "$PY" -m venv "$venv"
      "$venv/bin/python" -m pip install --quiet --upgrade pip
      "$venv/bin/python" -m pip install --quiet -e "$ROOT/$p[dev]" 2>/dev/null \
        || "$venv/bin/python" -m pip install --quiet -e "$ROOT/$p"
      "$venv/bin/python" -m pip install --quiet -e "$ROOT/handoffs"
      ;;
    *)
      echo "unknown project: $p" >&2; exit 2
      ;;
  esac
done

echo "done. Scheduled jobs: see each project's README (tcred-data/corp-credit/oil-and-gas scripts/install_launchd.sh,"
echo "macrobot scripts/launchd/install.sh, situation-monitor scripts/install_service.sh)."
