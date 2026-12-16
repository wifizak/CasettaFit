#!/usr/bin/env bash
# Deploy the committed HEAD in one command, as the clone's owner (not root):  deploy/deploy.sh
#
#   1. a release folder from HEAD, with its own virtualenv, and its tests
#   2. the release's system files put in place (deploy/install.sh: units, Nginx site)
#   3. stop, an online copy of casettafit.db, migrations, the switch to the release, start
#   4. a health check; if it fails, the previous release and the database copy go back
#
# It asks for the sudo password once.
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=/opt/CasettaFit
ENV=/etc/casettafit/casettafit.env
DATA=$BASE/data
SOCK=/run/casettafit/gunicorn.sock
UNITS="casettafit.service casettafit-backup.timer"
STOP="casettafit.service"
PY=/usr/bin/python3.10
[ "$(id -u)" -ne 0 ] || { echo "Run it as the clone's owner, not root." >&2; exit 1; }
exec 9>"$BASE/deploy.lock"; flock -n 9 || { echo "Another deploy is running." >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "Commit your changes first." >&2; exit 1; }

echo "1. Building $(git log -1 --format='%h %s')"
release="$BASE/releases/$(date +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD)"
mkdir -p "$release"
git archive HEAD | tar -x -C "$release"
"$PY" -m venv "$release/.venv"
"$release/.venv/bin/pip" install -q --disable-pip-version-check -r "$release/app/requirements.txt"
testlog=$(mktemp)
if ! (cd "$release" && .venv/bin/python -m unittest discover -s app/tests -t . >"$testlog" 2>&1); then
    grep -vE "^(DEBUG|INFO)" "$testlog" | tail -n 40 >&2
    rm -f "$testlog"; rm -rf "${release:?}"
    echo "Tests failed; nothing changed." >&2
    exit 1
fi
rm -f "$testlog"
# Run a command as casettafit in the new release, with the settings file loaded.
as_app() {
    sudo -u casettafit env -i PATH=/usr/bin:/bin sh -c \
        "set -a && . '$ENV' && set +a && cd '$release/app' && PYTHONPATH='$release' PYTHONDONTWRITEBYTECODE=1 FLASK_APP=wsgi.py $1"
}

echo "2. System files"
sudo "$release/deploy/install.sh" || { rm -rf "${release:?}"; echo "Fit still runs the previous release. Lines above show any system file that did change." >&2; exit 1; }

echo "3. Switching"
before=$(readlink "$BASE/current" 2>/dev/null || true)
copied=no
# Back to the previous release, with the database as it was before this deploy.
go_back() {
    if [ -z "$before" ]; then
        echo "There was no previous release to go back to." >&2
        return
    fi
    # shellcheck disable=SC2086
    sudo systemctl stop $STOP 2>/dev/null || true
    if [ "$copied" = yes ]; then
        sudo -u casettafit sh -c "cd '$DATA' && rm -f casettafit.db-wal casettafit.db-shm && cp before-deploy.db casettafit.db"
    fi
    ln -sfn "$before" "$BASE/current"
    # shellcheck disable=SC2086
    sudo systemctl start $UNITS
    echo "Went back to $before, with the database as it was before this deploy." >&2
}
# Any failure from here to the switch: back to the previous release, so Fit isn't left stopped.
trap 'echo "Switching failed." >&2; go_back; rm -rf "${release:?}"; exit 1' ERR
# shellcheck disable=SC2086
sudo systemctl stop $STOP
if sudo -u casettafit test -e "$DATA/casettafit.db"; then
    # SQLite's online backup, checked, written under a temporary name and renamed when complete.
    sudo -u casettafit "$PY" - "$DATA/casettafit.db" "$DATA/before-deploy.db" <<'PYEOF'
import os, sqlite3, sys
src_path, dst_path = sys.argv[1], sys.argv[2]
tmp = dst_path + '.tmp'
if os.path.exists(tmp):
    os.remove(tmp)
src = sqlite3.connect(src_path)
dst = sqlite3.connect(tmp)
src.backup(dst)
src.close()
result = dst.execute('PRAGMA integrity_check').fetchone()[0]
dst.close()
if result != 'ok':
    os.remove(tmp)
    sys.exit('The database copy failed its integrity check: ' + result)
os.replace(tmp, dst_path)
PYEOF
    copied=yes
    echo "Database copied to $DATA/before-deploy.db"
    managed=$(sudo -u casettafit "$PY" -c "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute(\"SELECT count(*) FROM sqlite_master WHERE type='table' AND name='alembic_version'\").fetchone()[0])" "$DATA/casettafit.db")
    if [ "$managed" = 1 ]; then
        if ! as_app "'$release/.venv/bin/flask' db upgrade"; then
            echo "The migration failed." >&2
            go_back
            rm -rf "${release:?}"
            exit 1
        fi
    else
        echo "The database has no alembic_version table, so migrations were skipped." >&2
    fi
else
    echo "No database at $DATA/casettafit.db yet; nothing to copy or migrate." >&2
fi
ln -sfn "$release" "$BASE/current"
trap - ERR
# shellcheck disable=SC2086
sudo systemctl enable -q --now $UNITS || true    # a unit that doesn't start fails the health check below

echo "4. Health check"
# Through the app's own socket (www-data can open it; aira can't), as a local caller so the answer has
# every part. Good when it answers and its database works: a late backup also fails /healthz, but going
# back to older code wouldn't fix it.
answer=""
for _ in $(seq 45); do
    answer=$(sudo -u www-data curl -s --max-time 2 --unix-socket "$SOCK" -H 'X-Real-IP: 127.0.0.1' http://localhost/healthz || true)
    if printf '%s' "$answer" | "$PY" -c 'import json, sys; sys.exit(json.load(sys.stdin).get("db") != "ok")' 2>/dev/null; then
        echo "Health: $answer"
        echo "Live: $release"
        ls -1d "$BASE"/releases/*/ | sort | head -n -4 | while read -r old; do
            [ "${old%/}" = "$release" ] || rm -rf -- "$old"
        done
        exit 0
    fi
    sleep 1
done
echo "The health check failed (last answer: ${answer:-none}): journalctl -u casettafit -n 50 --no-pager" >&2
go_back
exit 1
