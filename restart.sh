#!/bin/sh
# Restart the Kopitiam Telegram relay in the background, detached from any terminal.
# Output that is not in kopitiam.log (for example a crash traceback) goes to kopitiam.log.stderr.
set -e
cd "$(dirname "$0")"

pkill -f "kopitiam.py" 2>/dev/null || true
sleep 2

# stderr also gets every log line, so start it fresh on each restart to keep it small.
nohup caffeinate -i .venv/bin/python kopitiam.py >/dev/null 2>kopitiam.log.stderr &
sleep 5

if pgrep -f "kopitiam.py" >/dev/null; then
  echo "Relay running (commit $(git log -1 --format=%h))"
  tail -3 kopitiam.log
else
  echo "Relay did not start. Last errors:"
  tail -20 kopitiam.log.stderr
  exit 1
fi
