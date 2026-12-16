#!/usr/bin/env bash
# One-time setup for the release layout. Run it with sudo from the clone:  sudo deploy/install.sh
# Safe to run again. It creates the user, folders and settings file, and never overwrites the settings
# file, the systemd unit or the Nginx site if they exist. It doesn't restart anything or reload Nginx.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(id -u)" -eq 0 ] || { echo "Run it with sudo." >&2; exit 1; }
[ -x /usr/bin/python3.10 ] || { echo "python3.10 and python3.10-venv are needed first." >&2; exit 1; }
BASE=/opt/CasettaFit
ETC=/etc/casettafit
OWNER=${SUDO_USER:-root}

# The app's own user. Nginx (www-data) joins its group to open the socket and read uploads.
id casettafit >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin casettafit
id -nG www-data | grep -qw casettafit || usermod -aG casettafit www-data

# Code: releases are made by the clone's owner and only read by the app.
install -d -o "$OWNER" -m 755 "$BASE" "$BASE/releases"
# Everything the app writes, outside every release.
install -d -o casettafit -g casettafit -m 700 "$BASE/data"
install -d -o casettafit -g casettafit -m 750 "$BASE/uploads" "$BASE/uploads/gyms" "$BASE/uploads/profiles"
install -d -o casettafit -g casettafit -m 750 "$BASE/backups"

# Settings and secrets. A new SECRET_KEY is made once and never printed.
install -d -o root -g casettafit -m 750 "$ETC"
if [ ! -e "$ETC/casettafit.env" ]; then
    key=$(python3.10 -c "import secrets; print(secrets.token_urlsafe(48))")
    (umask 077; sed "s|^SECRET_KEY=$|SECRET_KEY=$key|" deploy/casettafit.env.example > "$ETC/casettafit.env")
    echo "Wrote $ETC/casettafit.env with a new SECRET_KEY."
else
    echo "Kept the existing $ETC/casettafit.env."
fi
chown root:casettafit "$ETC/casettafit.env"; chmod 640 "$ETC/casettafit.env"

# Unit and Nginx site: installed only on a new server. On a server that has them, install them by hand
# (README "Deploy", the switch) so the live site never changes before the first release exists.
if [ ! -e /etc/systemd/system/casettafit.service ]; then
    install -m 644 deploy/casettafit.service /etc/systemd/system/casettafit.service
    systemctl daemon-reload
    echo "Installed casettafit.service."
else
    echo "Kept the existing casettafit.service (install deploy/casettafit.service by hand to switch)."
fi
# The nightly backup (flask backup). Installed and enabled if missing, not started: there is no
# release to back up with until the first deploy.
if [ ! -e /etc/systemd/system/casettafit-backup.service ]; then
    install -m 644 deploy/casettafit-backup.service deploy/casettafit-backup.timer /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable casettafit-backup.timer
    echo "Installed and enabled casettafit-backup.timer; start it after the first deploy (README)."
else
    echo "Kept the existing casettafit-backup.service and timer."
fi
if [ ! -e /etc/nginx/sites-available/casettafit ]; then
    install -m 644 deploy/nginx-casettafit.conf /etc/nginx/sites-available/casettafit
    echo "Installed the Nginx site; link it into sites-enabled, then nginx -t and reload."
else
    echo "Kept the existing Nginx site (install deploy/nginx-casettafit.conf by hand to switch)."
fi
echo "Done. Next: deploy/deploy.sh as $OWNER."
