#!/bin/sh
# Restart the Kopitiam Telegram relay in the background, detached from any terminal.
# Output that is not in logs/kopitiam.log (for example a crash traceback) goes to logs/kopitiam.log.stderr.
set -e
cd "$(dirname "$0")"
mkdir -p logs data

pkill -f "[Pp]ython -m kopitiam" 2>/dev/null || true
sleep 2

# stderr also gets every log line, so start it fresh on each restart to keep it small.
nohup caffeinate -i .venv/bin/python -m kopitiam >/dev/null 2>logs/kopitiam.log.stderr &
sleep 5

if pgrep -f "python -m kopitiam" >/dev/null; then
  echo "Relay running (commit $(git log -1 --format=%h))"
  tail -3 logs/kopitiam.log
else
  echo "Relay did not start. Last errors:"
  tail -20 logs/kopitiam.log.stderr
  exit 1
fi
