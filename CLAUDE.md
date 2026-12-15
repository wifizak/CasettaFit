# Casetta Fit

Self-hosted workout tracker (Flask, SQLite, Gunicorn behind Nginx) at https://fit.casettacloud.com on aira-cc.
Read README.md "Where it runs" and "Deploy" first.

## Where and how

- This clone (`/opt/CasettaFit` today, `/opt/CasettaFit/app` once it moves; owner `aira`) is where code is edited,
  tested and committed. **Nothing runs from it.** The service runs `/opt/CasettaFit/current`, a symlink to a release
  copy in `/opt/CasettaFit/releases/`. Never edit a release.
- Zak does all commits and pushes. Never commit or push: leave the change in the working tree with the tests passing,
  and say it is ready.
- To ship, after Zak commits: `deploy/deploy.sh` as `aira`. It asks for the sudo password, which only Zak types.
- `deploy.sh` replaces the code only. Changes to `deploy/casettafit.service`, `deploy/nginx-casettafit.conf` or
  `/etc/casettafit/casettafit.env` are installed by hand, by Zak: say exactly what to run (README "Deploy").
- Tests: `.venv/bin/python -m unittest discover -s app/tests -t . -v` from the repo root. No pytest.

## Rules

- `/opt/CasettaFit/data/casettafit.db` holds Zak's real workout data. Never write to it, copy it off the server or
  print its rows. `aira` can't read `data/` anyway; ask Zak for counts when needed.
- Never read or print `/etc/casettafit/casettafit.env` (SECRET_KEY).
- Everything the app writes goes through a setting (`DATABASE_URL`, `CASETTAFIT_UPLOAD_DIR`, `CASETTAFIT_LOG_FILE`),
  never a path relative to the code: a release is read-only to the app.
- Fit has one service, `casettafit.service`. Casetta Ops watches it by these names: keep the unit name, the socket
  `/run/casettafit/gunicorn.sock`, `/healthz` and its answers, `/var/log/nginx/casettafit_error.log`, and the
  `include /etc/nginx/snippets/casettaops.conf;` line in the Nginx site.
- The Alembic migrations (`app/app/migrations`) don't cover every model table yet. A model change needs a reviewed
  migration; don't run `flask db` commands against the live database.
- The version string lives only in `app/version.py`.
