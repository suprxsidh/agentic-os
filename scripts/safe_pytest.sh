#!/bin/bash
# Run pytest with a memory cap and a time cap, so a runaway test can not eat the machine.
# Usage: scripts/safe_pytest.sh [pytest args]      Caps: SAFE_PYTEST_MB (default 2000), SAFE_PYTEST_SECONDS (default 300)
set -u
MAX_MB="${SAFE_PYTEST_MB:-2000}"; MAX_S="${SAFE_PYTEST_SECONDS:-300}"
uv run pytest "$@" &
pid=$!; start=$SECONDS
while kill -0 "$pid" 2>/dev/null; do
  sleep 0.5
  # the whole process tree under the pytest launcher: uv, python and anything the tests start
  kb=$(ps -axo pid=,ppid=,rss= | awk -v root="$pid" '{p[$1]=$2; r[$1]=$3} END {for (i in p) {x=i; while (x && x!=root) x=p[x]; if (x==root) s+=r[i]} print s+0}')
  if [ "$((kb/1024))" -gt "$MAX_MB" ] || [ "$((SECONDS-start))" -gt "$MAX_S" ]; then
    echo "safe_pytest: stopped (memory $((kb/1024)) MB, time $((SECONDS-start)) s; caps ${MAX_MB} MB, ${MAX_S} s)" >&2
    pkill -TERM -P "$pid" 2>/dev/null; kill -TERM "$pid" 2>/dev/null; sleep 1; pkill -KILL -P "$pid" 2>/dev/null; kill -KILL "$pid" 2>/dev/null
    exit 99
  fi
done
wait "$pid"
