#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENTD_BIN="$REPO_ROOT/.venv/bin/agentd"
PLIST_SRC="$REPO_ROOT/packaging/com.suprasidh.agentd.plist"
PLIST_DEST="$HOME/Library/LaunchAgents/com.suprasidh.agentd.plist"

if [ ! -x "$AGENTD_BIN" ]; then
    echo "error: $AGENTD_BIN not found — run 'uv sync --extra ui' first" >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
sed -e "s#__AGENTD_BIN__#$AGENTD_BIN#" -e "s#__HOME__#$HOME#" "$PLIST_SRC" > "$PLIST_DEST"

launchctl unload "$PLIST_DEST" 2>/dev/null || true
launchctl load "$PLIST_DEST"

echo "installed and loaded: $PLIST_DEST"
echo "logs: $HOME/Library/Logs/agentd.log"
