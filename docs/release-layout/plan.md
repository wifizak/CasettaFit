# Casetta Fit: move to the release layout (plan)

Status: plan only. Nothing has been changed on the server or in the repo.

## Today

| What | Where |
|---|---|
| Git clone (repo root) | `/opt/CasettaFit` (owner `aira`) |
| Python package `app`, and what systemd runs | `/opt/CasettaFit/app` |
| Unit | `/etc/systemd/system/casettafit.service`: user `casettafit`, 3 workers, `WorkingDirectory=/opt/CasettaFit/app`, venv `app/venv` (Python 3.10), `PYTHONPATH=/opt/CasettaFit`, `DATABASE_URL` set inline, `ProtectSystem=full` |
| Socket | `/run/casettafit/gunicorn.sock` (`RuntimeDirectory`, `--umask 007`; `www-data` is in group `casettafit`) |
| Nginx | `/etc/nginx/sites-available/casettafit`: `/static/`, icons and manifest aliased into `/opt/CasettaFit/app/static/` |
| Database | `/opt/CasettaFit/data/casettafit.db`, already outside the code (dir `casettafit`, 700) |
| Timers, cron, backup job | none |

## Inventory

1. **Where the clone lives.** The layout puts the clone at `/opt/CasettaFit/app`. Here that is the package folder,
   and it is also the code that is live. The clone can only move there after the switch is proven. Until then the
   clone stays at `/opt/CasettaFit`, and `releases/`, `current`, `data/` and `uploads/` sit inside its folder, ignored by git.
   Final step 7 moves it (a fresh clone into `/opt/CasettaFit/app`, so the package becomes `app/app/`).
2. **Database.** It is already in `data/`. Only `DATABASE_URL` moves, from the unit into the settings file. The data
   does not move.
3. **Uploads** (`app/static/uploads/gyms` and `profiles`, 4.9 MB). The app writes them, and Nginx serves them through the
   `/static/` alias. The code uses paths relative to the working folder (`profile.py`, `admin.py`, `gym.py`). The change:
   one setting, `CASETTAFIT_UPLOAD_DIR`. Its default is today's folder, so the old layout keeps working. In the new
   layout it points to `/opt/CasettaFit/uploads`, and Nginx gets a `location /static/uploads/` alias to it. URLs don't
   change; the database stores `/static/uploads/gyms/<file>`.
   - **Existing bug:** creating a gym saves the picture to `app/app/static/uploads/gyms` (path `app/static/...`
     relative to `app/`). Nginx doesn't serve that folder, so the picture is broken. Editing a gym deletes the old picture
     from that same wrong folder. One setting fixes both. This can't be avoided: a release can't be written to, so the
     wrong folder can't exist any more. The stray folder holds one file, and a copy of it is already in the right place.
4. **Log file.** `logs/casettafit.log` is relative to the working folder. In a release it can't be written, and the
   app would fail to start. The change: a `CASETTAFIT_LOG_FILE` setting whose default is today's path. The new layout
   uses `/opt/CasettaFit/data/logs/casettafit.log`. Lines to stderr (journald) are unchanged.
5. **SECRET_KEY.** The live unit doesn't set it, so production uses the built-in default, which is in the public
   repo. It moves to `/etc/casettafit/casettafit.env`. **Decision needed** (below).
6. **Dependencies.** `app/requirements.txt` is missing 16 packages the app needs, Flask-SQLAlchemy among them. A
   fresh virtualenv built from it would not start. The change: pin exactly what the live venv has (`pip freeze`), so a
   release gets the same versions. Python stays 3.10.
7. **Virtualenvs.** `app/venv` is live, and `venv/` at the repo root is unused. Each release gets `.venv`. The clone
   gets a `.venv` for running tests. The old ones are deleted in step 7.
8. **Built files.** None. Icons, logos and `sw.js` are committed, and CoreUI comes from a CDN. Nothing to build.
9. **Migrations.** `app/app/migrations` has 2 revisions covering 26 tables, but the models have 28.
   `user_exercise_tiers` came from hand-written SQL, and `skipped_exercise` has no migration at all. I can't read
   `data/`, so the live database's Alembic state is unknown. If it has no `alembic_version` table,
   `flask db upgrade` would try to create tables that already exist, and fail. The change: `deploy.sh` runs the upgrade
   only when `alembic_version` exists, and otherwise stops before anything has changed. Bringing the migrations in
   line with the models is **separate work**.
10. **Out-of-date install files** in the repo: `casettafit.service` and `app/casettafit.service` (old users, TCP port),
    `casettafit-nginx.conf`, `app/nginx.conf`, `app/setup.sh` and `app/setup_ssl*.sh`. None of them match the live
    install. `deploy/` replaces them. **Decision needed:** delete them in this change?
11. **Permissions.** `data/` stays `casettafit`, 700. `uploads/` becomes `casettafit:casettafit`, 750; Nginx
    (`www-data`, in group `casettafit`) reads it, and files are created 660 under the existing umask. `releases/` is
    `aira`, 755. The unit moves to `ProtectSystem=strict` with `ReadWritePaths=` limited to `data/` and `uploads/`,
    so the app cannot write into a release.
12. **Separate work, not in this move:** a backup job (Fit has none). Nginx listening on 127.0.0.1 so `/healthz`
    can show `db` and `version` locally. Fit already runs as its own user on a Unix socket, so nothing to note there.

## Casetta Ops: nothing changes

Unit `casettafit.service`, error log `/var/log/nginx/casettafit_error.log`, `/healthz` and its answers, and the socket
`/run/casettafit/gunicorn.sock` all stay the same. Ops' `registry.cc.toml` needs no edit. Fit's site has no
`include snippets/casettaops.conf;`, and none is added.

## Repo changes (left uncommitted for Zak)

| File | Change |
|---|---|
| `deploy/deploy.sh` | new, steps below |
| `deploy/install.sh` | new: user, folders, settings file. Installs the unit and the Nginx file **only if none exists**, so it never replaces the live ones |
| `deploy/casettafit.service`, `deploy/nginx-casettafit.conf`, `deploy/casettafit.env.example` | new; names, socket and log paths as today, code paths via `/opt/CasettaFit/current` |
| `app/config.py`, `app/__init__.py`, `app/routes/{profile,admin,gym}.py` | upload folder and log file from settings, defaults as today |
| `app/requirements.txt` | full pins from the live venv |
| `.gitignore` | `/releases/ /current /deploy.lock /data/ /uploads/ /backups/` |
| `app/tests/` | tests for the upload and log settings |
| `README.md`, new `CLAUDE.md` | layout and deploy command |

`deploy.sh` follows Ops' shape, with these differences: Python 3.10, `pip install -r app/requirements.txt`, tests by
`python -m unittest`, and the service is never stopped: the database copy is SQLite's online backup, and the old
code keeps serving until the one restart (Ops stops its services first). It checks health with `sudo -u www-data curl --unix-socket /run/casettafit/gunicorn.sock`, because
`aira` can't open the socket.

## The switch (Zak runs each step)

1. **Commit and push** the change. Deploying it in the old layout still works, because every new setting defaults to
   today's path.
2. **Prepare:** `sudo deploy/install.sh` (creates `uploads/`, `data/logs/` and `/etc/casettafit/casettafit.env`,
   and doesn't touch the live unit or Nginx). Then copy the uploads (`cp -a`, not move), and look over the settings file.
3. **First release:** `deploy/deploy.sh`. It makes the release and points `current` at it. The unit still runs from
   the clone.
4. **Switch:** save copies of the old unit and Nginx file, install the new ones, `daemon-reload`, `nginx -t`,
   restart, reload. Downtime is one restart.
5. **Check:** `/healthz` through the socket and from outside, sign in, upload a profile picture and see it, the
   log file is growing in `data/logs/`. There is no backup run to check.
6. **Go back if needed:** reinstall the saved unit and Nginx file, `daemon-reload`, restart, reload. The old uploads
   and log are still in place. Pictures uploaded after the switch would need copying back.
7. **When Zak says done:** move the clone to `/opt/CasettaFit/app`, then delete `app/venv`, `venv/` and the old upload
   and log folders.

Exact commands for each step come with the change.
