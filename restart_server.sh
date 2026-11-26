#!/usr/bin/env bash
# Safely restarts ONLY the Antigravity Mobile server listening on :8080
# without touching connected clients like cloudflared.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${AGY_PORT:-8080}"
UID_NUM="$(id -u)"

if launchctl print "gui/$UID_NUM/com.antigravity.mobile-server" >/dev/null 2>&1; then
  echo "Restarting LaunchAgent com.antigravity.mobile-server..."
  launchctl kickstart -k "gui/$UID_NUM/com.antigravity.mobile-server"
  sleep 1
  echo "Restarted com.antigravity.mobile-server on :$PORT"
  exit 0
fi

LISTEN_PIDS="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN || true)"
if [[ -n "$LISTEN_PIDS" ]]; then
  echo "Stopping server PID(s) listening on :$PORT -> $LISTEN_PIDS"
  kill $LISTEN_PIDS 2>/dev/null || true
  sleep 1
fi

nohup /usr/bin/python3 -u "$APP_DIR/server.py" >> "$APP_DIR/server.log" 2>&1 &
NEW_PID=$!
sleep 1
echo "Started Antigravity Mobile server (PID $NEW_PID) on :$PORT"
