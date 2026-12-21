#!/bin/zsh
# Install (or reinstall) the weekday macrobot refresh as a per-user LaunchAgent.
#   scripts/launchd/install.sh            # install + load
#   scripts/launchd/install.sh --remove   # unload + delete
set -eu
REPO="${0:A:h:h:h}"
LABEL=com.macrobot.daily-refresh
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$DEST"; echo "removed $LABEL"; exit 0
fi
mkdir -p "$REPO/logs" "$HOME/Library/LaunchAgents"
sed "s#REPO_PATH#$REPO#g" "$REPO/scripts/launchd/$LABEL.plist" > "$DEST"
plutil -lint "$DEST"
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "installed $LABEL -> $DEST"
launchctl print "gui/$(id -u)/$LABEL" | grep -E "state|path" | head -3
