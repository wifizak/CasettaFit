#!/usr/bin/env bash
# Deploy the committed HEAD: a release copy with its own virtualenv, tests, a database copy, migrations,
# the switch and a health check. If the health check fails it goes back to the previous release.
# Run it from the clone as its owner (not root):  deploy/deploy.sh
# It uses sudo only for systemctl and to run commands as casettafit or www-data.
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=/opt/CasettaFit
ENV=/etc/casettafit/casettafit.env
DB=$BASE/data/casettafit.db
SOCK=/run/casettafit/gunicorn.sock
UNIT=casettafit.service
PY=/usr/bin/python3.10
KEEP=4

# 1. Not root, one deploy at a time.
[ "$(id -u)" -ne 0 ] || { echo "Run it as the clone's owner, not root." >&2; exit 1; }
exec 9>"$BASE/deploy.lock"; flock -n 9 || { echo "Another deploy is running." >&2; exit 1; }

# 2. Only committed code ships.
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "Commit your changes first." >&2; exit 1; }

# 3. The release: tracked files of HEAD only.
release="$BASE/releases/$(date +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD)"
live=no
cleanup() { [ "$live" = yes ] || rm -rf "${release:?}"; }
trap cleanup EXIT
mkdir -p "$release"
git archive HEAD | tar -x -C "$release"

# 4. Build: its own virtualenv. Fit has no front-end build.
"$PY" -m venv "$release/.venv"
"$release/.venv/bin/pip" install -q --disable-pip-version-check -r "$release/app/requirements.txt"

# 5. Tests, in the release. On failure nothing live has changed.
testlog=$(mktemp)
if ! (cd "$release" && .venv/bin/python -m unittest discover -s app/tests -t . >"$testlog" 2>&1); then
    grep -vE "^(DEBUG|INFO)" "$testlog" | tail -n 40 >&2
    rm -f "$testlog"
    echo "Tests failed; nothing changed." >&2
    exit 1
fi
rm -f "$testlog"

# 6. Database: an online copy (SQLite's backup, checked), then migrations as casettafit with the settings.
as_app() {  # run a command as casettafit in the new release, with the settings file loaded
    sudo -u casettafit env -i PATH=/usr/bin:/bin sh -c \
        "set -a && . '$ENV' && set +a && cd '$release/app' && PYTHONPATH='$release' PYTHONDONTWRITEBYTECODE=1 FLASK_APP=wsgi.py $1"
}
if sudo -u casettafit test -e "$DB"; then
    sudo -u casettafit "$PY" - "$DB" "$BASE/data/before-deploy.db" <<'PYEOF'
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
    echo "Database copied to $BASE/data/before-deploy.db"
    managed=$(sudo -u casettafit "$PY" -c "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute(\"SELECT count(*) FROM sqlite_master WHERE type='table' AND name='alembic_version'\").fetchone()[0])" "$DB")
    if [ "$managed" = 1 ]; then
        as_app "'$release/.venv/bin/flask' db upgrade"
    else
        echo "The database has no alembic_version table, so migrations were skipped." >&2
    fi
else
    echo "No database at $DB yet; nothing to copy or migrate." >&2
fi

# 7. Switch and restart.
before=$(readlink "$BASE/current" 2>/dev/null || true)
ln -sfn "$release" "$BASE/current"
live=yes
sudo systemctl restart "$UNIT"

# 8. Health, through the app's own socket (www-data can open it; aira can't). Asked as a local
#    caller, so the answer has every part. The release is good when it answers and its database
#    works: a late backup also makes /healthz fail, but going back to the old code wouldn't fix it.
healthy() {
    answer=""
    for _ in $(seq 45); do
        answer=$(sudo -u www-data curl -s --max-time 2 --unix-socket "$SOCK" \
            -H 'X-Real-IP: 127.0.0.1' http://localhost/healthz || true)
        if printf '%s' "$answer" | "$PY" -c 'import json, sys; sys.exit(json.load(sys.stdin).get("db") != "ok")' 2>/dev/null; then
            echo "Health: $answer"
            return 0
        fi
        sleep 1
    done
    echo "Last health answer: ${answer:-none}" >&2
    return 1
}

# 9. Healthy: keep the newest releases.
if healthy; then
    echo "Live: $release"
    ls -1d "$BASE"/releases/*/ | sort | head -n -"$KEEP" | while read -r old; do
        [ "${old%/}" = "$release" ] || rm -rf -- "$old"
    done
    exit 0
fi

# 10. Not healthy: go back.
echo "The health check failed: journalctl -u $UNIT -n 50 --no-pager" >&2
if [ -n "$before" ]; then
    ln -sfn "$before" "$BASE/current"
    sudo systemctl restart "$UNIT"
    echo "Went back to $before." >&2
else
    echo "There was no previous release to go back to." >&2
fi
echo "If this release changed the database, $BASE/data/before-deploy.db is the copy from before it." >&2
exit 1
