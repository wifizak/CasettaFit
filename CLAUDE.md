# Casetta Fit

Self-hosted workout tracker at https://fit.casettacloud.com, on aira-cc: Flask 3, SQLAlchemy 2, SQLite (WAL),
Gunicorn behind Nginx, Python 3.10. Programs, a calendar, live workout logging with RPE, gyms and equipment, goals,
reports. Installable as a PWA. Zak's own workout data lives in it.

Read README.md "Where it runs" and "Deploy" for the commands; this file is the context and the rules.

## Working here

- Zak does all commits and pushes, to `main`. **Never commit or push.** Leave the change in the working tree with the
  tests passing, list the files, and say it is ready.
- Claude can't use `sudo` (it needs Zak's password). Anything needing root, `systemctl`, or running as `casettafit`
  is handed to Zak as exact commands, with the reason for each, run from the clone's root. He runs them and pastes the
  output back.
- Tests, from the clone's root: `.venv/bin/python -m unittest discover -s app/tests -t . -v`. No pytest (no new
  packages without asking). The clone's `.venv` is for development only.
- Imports are `from app... import ...`: the repo root is on `PYTHONPATH` and the package is `app/`. Run things from
  the repo root.

## The release layout

| Path | What | Owner |
|---|---|---|
| `/opt/CasettaFit/app` | **the git clone**: edit, test, commit here. Nothing runs from it. The Python package is `app/` inside it (`/opt/CasettaFit/app/app/`), as in Cards and Ops | `aira` |
| `/opt/CasettaFit/releases/<YYYYmmdd-HHMMSS>-<sha>` | one copy of a commit per deploy, with its own `.venv`. Never edit one. 4 kept | `aira` |
| `/opt/CasettaFit/current` | symlink to the live release. systemd and Nginx use only this path | `aira` |
| `/opt/CasettaFit/data/` | `casettafit.db` (live data), `before-deploy.db` (copy from the last deploy). The old `logs/casettafit.log` is no longer written | `casettafit`, 700 |
| `/opt/CasettaFit/uploads/{gyms,profiles}` | uploaded pictures, served by Nginx at `/static/uploads/` | `casettafit`, 750 |
| `/opt/CasettaFit/backups/` | nightly `flask backup`: `backup-<UTC time>.tar.gz` and `integrity.json`, 14 kept | `casettafit`, 750 |
| `/etc/casettafit/casettafit.env` | `SECRET_KEY`, `CASETTA_DATABASE`, `CASETTA_BACKUP_DIR`, `CASETTA_UPLOAD_DIR` (old names `DATABASE_URL`, `CASETTAFIT_UPLOAD_DIR` still read); read by `EnvironmentFile=` | `root:casettafit`, 640 |

- **One service**, `casettafit.service` (source: `deploy/casettafit.service`): user `casettafit`, 3 sync workers,
  socket `/run/casettafit/gunicorn.sock`, `WorkingDirectory=/opt/CasettaFit/current/app`, `wsgi:app`
  (production config). `ProtectSystem=strict`: the app can write only `data/` and `uploads/`. No worker.
- **Backup**: `casettafit-backup.timer` (04:15 America/Chicago) runs `casettafit-backup.service` (oneshot, as
  `casettafit`, `flask backup`; sources in `deploy/`). It writes only `backups/`.
- **Nginx** site `/etc/nginx/sites-available/casettafit` (source: `deploy/nginx-casettafit.conf`), listening on
  172.31.10.22 only. `/static/` comes from `current/app/static/`, `/static/uploads/` from `uploads/`, everything
  else from the socket.
- **Ship**, after Zak commits: `deploy/deploy.sh` as `aira`, from the clone. It refuses uncommitted tracked changes.
  It builds the release from `git archive HEAD`, builds its `.venv`, runs the tests, takes an online copy of the
  database to `data/before-deploy.db`, runs `flask db upgrade` as `casettafit`, switches `current`, restarts, and
  checks `/healthz` for 45 s as a local caller, until `db` is `ok`. If the check fails it goes back to the
  previous release. (A late backup alone doesn't: older code wouldn't fix it.)
- `deploy.sh` replaces code only. Changes to `deploy/casettafit.service`, `deploy/casettafit-backup.{service,timer}`,
  `deploy/nginx-casettafit.conf` or the settings file are installed by Zak by hand (README "Deploy").
- `deploy/install.sh` is the one-time setup (sudo). Safe to rerun; never overwrites the settings file, unit or site.

What `aira` can and can't see: it can read journald (`journalctl -u casettafit`) and the Nginx logs
(`/var/log/nginx/casettafit_access.log`, `casettafit_error.log`). It can't read `data/`, `uploads/` or
`/etc/casettafit/`, and can't open the socket. Through Nginx:
`curl --resolve fit.casettacloud.com:443:172.31.10.22 https://fit.casettacloud.com/...`.

## How the app is built

- `app/__init__.py`: `create_app(config_name)`, the app factory. It sets SQLite pragmas on every connection
  (foreign keys on, WAL), registers the blueprints, and wires up Casetta Ops (below). Logs go only to stdout
  (journald), through `configure_logging()`; tests skip it.
- `app/config.py`: `development` (default), `production` (`wsgi.py`). Every path the app writes comes from a setting,
  with a default inside `app/` for development: the database (`CASETTA_DATABASE`, or `DATABASE_URL`, which wins),
  `UPLOAD_FOLDER` (`CASETTA_UPLOAD_DIR`, or the old `CASETTAFIT_UPLOAD_DIR`), `CASETTA_BACKUP_DIR`. **Never write to a path relative to the code or the working folder**: a release
  is read-only to the app. Uploads go through `app.utils.upload_dir('gyms'|'profiles')`.
- `app/models.py` (28 tables, plus `ops_counters` for Casetta Ops). Programs: `Program → ProgramWeek → ProgramDay → ProgramSeries → ProgramExercise`.
  Running one: `ProgramInstance → ScheduledDay` (one per date) `→ WorkoutSession → WorkoutSet`. Library and gyms:
  `MasterExercise`, `MasterEquipment`, `UserGym`, `GymMembership`, `GymEquipment`, `GymExercise`. Per user: profile,
  body metrics, goal, exercise tiers and preferences.
- `app/routes/`: one blueprint per area (auth, main, admin, exercises, equipment, gym, programs, calendar,
  workout, history, reports, goals, profile). Everything needs sign-in (Flask-Login,
  `session_protection='strong'`) except `/auth/*`, `/sw.js`, `/manifest.json`, `/healthz` and `/metrics`. Admin pages use
  `admin_required` in `admin.py`. The live workout page calls JSON endpoints under `/workout/api/session/<id>/...`.
  CSRF (Flask-WTF) covers the HTML forms only, not those JSON endpoints.
- Front end: Jinja templates and CoreUI 5 from a CDN. Nothing to build; icons and logos are committed.
- **Service worker** `app/static/sw.js`: images, CSS and JS are cache-first; pages and `/api/` are network-first.
  Nginx serves `/static/` with `immutable`, 30 days. When static files change, bump the version in `sw.js`
  (`casettafit-v1.1.8` now), or browsers keep the old ones. It also means a picture "showing" in the browser
  doesn't prove the server served it: check the access log or `curl`.
- **Casetta Ops** (contract v2, README "Casetta Ops"): `app/casetta_ops.py` and `app/static/js/ops-beacon.js` are
  copies of Ops' originals (`/opt/CasettaOps/app/client/`). **Never edit them**: a fix goes into Ops' original and
  every app gets the new copy. They give `/healthz` (`db`, `backup`, `version` for loopback `X-Real-IP` callers),
  `/metrics` (loopback only, else 404), request IDs, the log format and `flask backup`. Fit supplies `OPS_EVENTS`
  (`app/__init__.py`) and calls `count_event(db.session, name)` in the same transaction as each event; a new event
  needs a test in `app/tests/test_events.py` and a README row. Tests: `test_health.py`, `test_events.py`; Ops
  tests `casetta_ops.py` itself. It caches answers 15 s; tests patch `app.casetta_ops.CACHE_SECONDS` to 0.
- Tests (`app/tests/`) use `unittest` with a temporary database. Give an app its own config without touching
  `config.py`: `mock.patch.dict(config, {'name': SubclassOfDevelopmentConfig})`, then `create_app('name')`.
  Test discovery imports `app` before any test module, so setting environment variables inside a test module is too
  late for `config.py`.

## Rules

- `data/casettafit.db` is Zak's real workout data. Never write to it, copy it off the server or print its rows. Ask
  Zak for counts if needed.
- Never read or print `/etc/casettafit/casettafit.env`.
- Casetta Ops watches Fit by these names. Keep them, or tell Zak exactly what changed: the units `casettafit.service`
  and `casettafit-backup.{service,timer}`, the socket `/run/casettafit/gunicorn.sock`, `/healthz`, `/metrics` and
  their answers, the event names, `/opt/CasettaFit/backups/`, `/var/log/nginx/casettafit_error.log`, and the
  `include /etc/nginx/snippets/casettaops.conf;` line in the Nginx site.
- Migrations: the live database is tracked by Alembic (`alembic_version`) and every deploy runs `flask db upgrade`.
  The migration scripts (`app/app/migrations`, 3 revisions) don't create every table the models have:
  `user_exercise_tiers` came from `migrations/add_user_exercise_tier.sql`, and `skipped_exercise` from elsewhere.
  So `flask db migrate` (autogenerate) would wrongly try to create them. Write each migration by hand, review it, and
  test it against a copy, never the live file.
- Don't change behaviour as a side effect of infrastructure work; say so when a fix is unavoidable.

## Open work

- Once the `c407a83` release (the last before Casetta Ops v2) is gone from `releases/`: drop `DATABASE_URL`, `CASETTAFIT_UPLOAD_DIR` and `CASETTAFIT_LOG_FILE`
  from the settings file, and delete `data/logs/`.
- Backups stay on this server (`/opt/CasettaFit/backups/`); there is no off-server copy yet.
- `app/seed.py` is broken (old imports). `email-validator==2.1.0` is yanked on PyPI (harmless warning).
  `exercises_old.py` and `create_old.html` are unused.
