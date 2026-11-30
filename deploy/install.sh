#!/bin/sh
# Install the Kopitiam relay as a systemd service on Ubuntu. Safe to run again (for example after new dependencies).
# Run from the checkout at /opt/kopitiam:  sudo /opt/kopitiam/deploy/install.sh
# It does not enable or start the service (two relays on the same tokens fight; see the cutover) and does not touch .env, config.local.toml or data/state.json (see deploy/SERVER.md).
set -eu

APP_DIR=/opt/kopitiam
SERVICE_USER=kopitiam

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo." >&2
  exit 1
fi
here="$(cd "$(dirname "$0")/.." && pwd)"
if [ "$here" != "$APP_DIR" ]; then
  echo "This checkout is at $here; it must be at $APP_DIR (the service file uses that path)." >&2
  exit 1
fi

echo "Installing system packages"
apt-get update -q
apt-get install -y -q python3 python3-venv git tzdata

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "Python 3.11 or newer is needed (Ubuntu 24.04 LTS has 3.12)." >&2
  exit 1
fi

if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  echo "Creating system user $SERVICE_USER"
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$SERVICE_USER"
fi

echo "Creating the venv and installing Python packages"
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

# logs/ and data/ hold friends' messages: only the service user can read them.
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 700 "$APP_DIR/logs" "$APP_DIR/data"

echo "Installing the systemd unit"
install -m 644 "$APP_DIR/deploy/kopitiam.service" /etc/systemd/system/kopitiam.service
systemctl daemon-reload

echo "Done. The service is installed but not enabled or started. Next: deploy/SERVER.md, steps 4 and 5."
