#!/usr/bin/env bash
# Stop a Labour Shield server started by scripts/run.sh (by port, loopback only).
set -euo pipefail
PORT="${PORT:-8765}"
PID="$(ss -ltnp 2>/dev/null | grep "127.0.0.1:${PORT}" | grep -oE 'pid=[0-9]+' | cut -d= -f2 | head -1 || true)"
if [ -n "${PID:-}" ]; then
  kill "$PID" && echo "Stopped Labour Shield (pid $PID, port $PORT)"
else
  echo "No Labour Shield server listening on 127.0.0.1:$PORT"
fi
