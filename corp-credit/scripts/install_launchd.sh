#!/bin/zsh
# Installs the daily update job (02:30 local; every source on the 5th, see scripts/update.sh) for the current user (macOS launchd).
set -e
cd "$(dirname "$0")/.."
PLIST=~/Library/LaunchAgents/com.corpcredit.update.plist
sed "s#/Users/td/corp-credit#$(pwd)#g" scripts/com.corpcredit.update.plist > "$PLIST"
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "installed $PLIST — runs daily at 02:30 (all sources on the 5th) (a run missed while asleep fires on wake; one missed while powered off is skipped). Test now with: launchctl start com.corpcredit.update"
