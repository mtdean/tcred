#!/bin/zsh
# Install (or reinstall) the always-on data service as a per-user LaunchAgent (macOS).
#   scripts/install_launchd.sh            # install + start
#   scripts/install_launchd.sh --remove   # stop + delete
set -eu
cd "$(dirname "$0")/.."
LABEL=com.tcred.data
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$PLIST"; echo "removed $LABEL"; exit 0
fi
mkdir -p logs "$HOME/Library/LaunchAgents"
sed "s#__REPO_DIR__#$(pwd)#g" scripts/$LABEL.plist > "$PLIST"
plutil -lint "$PLIST" >/dev/null
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL -> $PLIST"
echo "  restart: launchctl kickstart -k gui/$(id -u)/$LABEL"
echo "  logs:    $(pwd)/logs/data.err.log (and data.log)"
