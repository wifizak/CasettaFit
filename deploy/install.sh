#!/usr/bin/env bash
# Put Casetta Fit's system files in place from this copy of the repo: the system user, folders, the
# settings file (first time only, never read), systemd units and the Nginx site.
#
# deploy.sh runs it from each new release, so a change to any of these ships with the commit. On a new
# server run it once by hand first:  sudo deploy/install.sh
#
# Only what differs is changed, and each change is shown. systemd is reloaded only when a unit changed,
# Nginx only when its site changed and `nginx -t` passes; if the test fails, the site is put back as it
# was and nothing is reloaded. It touches only Fit's files.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(id -u)" -eq 0 ] || { echo "Run it with sudo." >&2; exit 1; }
[ -x /usr/bin/python3.10 ] || { echo "python3.10 and python3.10-venv are needed first." >&2; exit 1; }
BASE=/opt/CasettaFit
ETC=/etc/casettafit

# The app's own user. Nginx (www-data) joins its group to open the socket and read uploads.
id casettafit >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin casettafit
id -nG www-data | grep -qw casettafit || usermod -aG casettafit www-data
# Code is made by the clone's owner and only read by the app; what the app writes is outside every release.
install -d -o "${SUDO_USER:-root}" -m 755 "$BASE" "$BASE/releases"
install -d -o casettafit -g casettafit -m 700 "$BASE/data"
install -d -o casettafit -g casettafit -m 750 "$BASE/uploads" "$BASE/uploads/gyms" "$BASE/uploads/profiles" "$BASE/backups"
# Settings and secrets: made once, with a new SECRET_KEY, and never read or printed.
install -d -o root -g casettafit -m 750 "$ETC"
if [ ! -e "$ETC/casettafit.env" ]; then
    key=$(python3.10 -c "import secrets; print(secrets.token_urlsafe(48))")
    (umask 077; sed "s|^SECRET_KEY=$|SECRET_KEY=$key|" deploy/casettafit.env.example > "$ETC/casettafit.env")
    echo "Wrote $ETC/casettafit.env with a new SECRET_KEY."
fi
chown root:casettafit "$ETC/casettafit.env"; chmod 640 "$ETC/casettafit.env"

saved=$(mktemp -d)
trap 'rm -rf "$saved"' EXIT

# put SOURCE TARGET: install SOURCE at TARGET (root, 644) if they differ, showing how. Returns 1 when
# there was nothing to do. The old TARGET is kept in $saved, so it can be put back.
put() {
    local source=$1 target=$2
    [ -e "$target" ] && cmp -s "$source" "$target" && return 1
    echo "Changing $target"
    if [ -e "$target" ]; then
        diff -u "$target" "$source" | tail -n +3 | sed 's/^/    /' || true
        cp -p "$target" "$saved/$(echo "$target" | tr / _)"
    else
        echo "    (a new file)"
    fi
    install -o root -g root -m 644 "$source" "$target"
}

units=no
for unit in deploy/*.service deploy/*.timer; do
    put "$unit" "/etc/systemd/system/$(basename "$unit")" && units=yes
done
[ "$units" = no ] || systemctl daemon-reload

nginx=()
put deploy/nginx-casettafit.conf /etc/nginx/sites-available/casettafit && nginx+=(/etc/nginx/sites-available/casettafit)
if [ ! -e /etc/nginx/sites-enabled/casettafit ]; then
    ln -s /etc/nginx/sites-available/casettafit /etc/nginx/sites-enabled/casettafit
    nginx+=(/etc/nginx/sites-enabled/casettafit)
fi
if [ "${#nginx[@]}" -gt 0 ]; then
    if nginx -t -q; then
        systemctl reload nginx
        echo "Nginx reloaded."
    else
        for target in "${nginx[@]}"; do
            old="$saved/$(echo "$target" | tr / _)"
            if [ -e "$old" ]; then cp -p "$old" "$target"; else rm -f "$target"; fi
        done
        echo "nginx -t failed: Fit's Nginx site is back as it was and Nginx was not reloaded." >&2
        exit 1
    fi
fi
