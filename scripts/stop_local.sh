#!/usr/bin/env bash
# Stops the processes started by scripts/run_local.sh.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDS="$ROOT/logs/pids"
[ -f "$PIDS" ] || { echo "nothing to stop"; exit 0; }
while read -r pid; do kill "$pid" 2>/dev/null && echo "stopped $pid"; done < "$PIDS"
: > "$PIDS"
