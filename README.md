<p align="center">
  <img src="app/static/images/logos/TRANSPRNCY 1.png" alt="CasettaFit Logo" width="300">
</p>

# CasettaFit

**A powerful, self-hosted workout tracking application for home gym enthusiasts**

CasettaFit is a comprehensive fitness tracking platform that helps you plan workouts, log exercises, track progress, and achieve your strength training goals. Built with Flask and designed for easy self-hosting on your own server.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![Flask](https://img.shields.io/badge/flask-2.x-green.svg)](https://flask.palletsprojects.com/)

## Features

### Program & Workout Planning
- **Custom Programs**: Create multi-week training programs with progressive overload
- **Workout Days**: Organize exercises by day with series and supersets
- **Exercise Library**: Comprehensive exercise database with custom additions
- **Smart Suggestions**: Auto-populate weights based on previous performance

### Workout Execution
- **Live Workout Mode**: Execute workouts with real-time tracking
- **Mobile-Optimized**: Responsive design works great on phones and tablets
- **Previous Set History**: See your last performance for each exercise
- **RPE Tracking**: Log Rate of Perceived Exertion for each set
- **Rest Timers**: Automatic rest period countdown between sets
- **Skip Rest Option**: Toggle to skip rest timers when needed

### Progress Tracking
- **Workout History**: Complete log of all past workouts
- **Exercise Analytics**: Track progress over time for each exercise
- **Goal Setting**: Set and monitor fitness goals
- **Visual Reports**: Charts and graphs showing your progress

### Gym Management
- **Multiple Gyms**: Track different gym locations (home, commercial, etc.)
- **Equipment Tracking**: Manage available equipment at each location
- **Exercise-Gym Mapping**: Link exercises to specific gym equipment

### User Management
- **Admin Dashboard**: Manage multiple users
- **User Profiles**: Personal settings and preferences
- **Role-Based Access**: Admin and regular user roles

### Security & Deployment
- **Self-Hosted**: Keep your fitness data private on your own server
- **SSL/HTTPS Support**: Let's Encrypt certificates through certbot
- **Production Ready**: Gunicorn + NGINX, deployed as release copies with automatic rollback
- **Systemd Service**: Auto-start on boot, easy management

## Screenshots

### Dashboard & Calendar
The main dashboard gives you an overview of your training schedule and upcoming workouts.

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/v1/dash_mobile.JPG" alt="Mobile Dashboard" />
      <p align="center"><em>Dashboard - Mobile View</em></p>
    </td>
    <td width="50%">
      <img src="screenshots/v1/calendar_desktop.JPG" alt="Calendar Desktop" />
      <p align="center"><em>Workout Calendar - Desktop</em></p>
    </td>
  </tr>
</table>

### Program Management
Create and organize multi-week training programs with custom exercises and progression.

<p align="center">
  <img src="screenshots/v1/program_desktop.JPG" alt="Program Management" width="80%" />
  <br><em>Program Planning Interface</em>
</p>

### Workout Execution
Log your workouts with an intuitive interface optimized for both desktop and mobile use.

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/v1/execute_desktop.JPG" alt="Workout Execution Desktop" />
      <p align="center"><em>Live Workout - Desktop View</em></p>
    </td>
    <td width="50%">
      <img src="screenshots/v1/execute_mobile.JPG" alt="Workout Execution Mobile" />
      <p align="center"><em>Live Workout - Mobile View</em></p>
    </td>
  </tr>
</table>

### Exercise Library & Management
Browse and manage your exercise library with categories and custom additions.

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/v1/exercises_desktop.JPG" alt="Exercise Library" />
      <p align="center"><em>Exercise Library</em></p>
    </td>
    <td width="50%">
      <img src="screenshots/v1/equipment_desktop.JPG" alt="Equipment Management" />
      <p align="center"><em>Equipment Management</em></p>
    </td>
  </tr>
</table>

### Gym & History Tracking
Manage multiple gym locations and review your complete workout history.

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/v1/gym_desktop.JPG" alt="Gym Management" />
      <p align="center"><em>Gym Setup & Management</em></p>
    </td>
    <td width="50%">
      <img src="screenshots/v1/history_desktop.JPG" alt="Workout History" />
      <p align="center"><em>Workout History & Analytics</em></p>
    </td>
  </tr>
</table>

### Mobile Schedule View
Plan and schedule your workouts with the mobile-friendly calendar interface.

<p align="center">
  <img src="screenshots/v1/schedule_mobile.JPG" alt="Schedule Mobile" width="40%" />
  <br><em>Mobile Schedule Planning</em>
</p>

## Where it runs

Casetta Fit runs on aira-cc at https://fit.casettacloud.com. You edit in one folder, every deploy makes a
fresh copy of a commit, and the service runs whichever copy is live.

| Path | What | Owner |
|---|---|---|
| `/opt/CasettaFit` | the app's folder (not a repo). `CLAUDE.md` and `.claude/` here are Claude Code's, kept outside git | `aira` |
| `/opt/CasettaFit/app` | the git clone: edit, test and commit here. Nothing runs from it | `aira` |
| `/opt/CasettaFit/releases/<YYYYmmdd-HHMMSS>-<sha>` | one copy per deploy, never edited. The 4 newest are kept | `aira` |
| `/opt/CasettaFit/current` | symlink to the live release. systemd and Nginx use only this path | `aira` |
| `/opt/CasettaFit/data/casettafit.db` | the database (SQLite, WAL) | `casettafit`, 700 |
| `/opt/CasettaFit/data/before-deploy.db` | online copy of the database taken by the last deploy | `casettafit` |
| `/opt/CasettaFit/uploads/{gyms,profiles}` | uploaded pictures, served at `/static/uploads/` | `casettafit`, 750 |
| `/opt/CasettaFit/backups/` | nightly backups: `backup-<UTC time>.tar.gz` (`db.sqlite3` and `uploads/`), `integrity.json`; 14 kept | `casettafit`, 750 |
| `/etc/casettafit/casettafit.env` | settings and `SECRET_KEY`, read by the unit's `EnvironmentFile=`. Never print or commit it | `root:casettafit`, 640 |
| `/opt/CasettaFit/deploy.lock` | stops two deploys running at once | `aira` |

The web app is one service, `casettafit.service`: Gunicorn, 3 workers, user `casettafit`, socket
`/run/casettafit/gunicorn.sock`. `casettafit-backup.timer` runs `casettafit-backup.service` (`flask backup`)
every night at 04:15 Chicago time. There is no worker. Nginx's site is
`/etc/nginx/sites-available/casettafit`, with logs in `/var/log/nginx/casettafit_access.log` and
`casettafit_error.log`. The app logs only to stdout, so its log is journald's.

### Settings

| Variable | What | Default if unset |
|---|---|---|
| `SECRET_KEY` | signs sessions | an insecure development key |
| `CASETTA_DATABASE` | the database file | `app/casettafit.db` |
| `CASETTA_BACKUP_DIR` | where `flask backup` writes, and `/healthz` and `/metrics` look | none: no backup part in `/healthz` |
| `CASETTA_UPLOAD_DIR` | uploaded pictures | `app/static/uploads` |

The `CASETTA_*` names are the same in every Casetta app. The old names still work while a settings file
has them: `DATABASE_URL` (a SQLAlchemy URL, which wins over `CASETTA_DATABASE`) and `CASETTAFIT_UPLOAD_DIR`.
`CASETTAFIT_LOG_FILE` is no longer read.

`deploy/casettafit.env.example` lists them as used on the server.

## Deploy

A deploy is one command. After the change is committed and pushed, from the clone, as `aira`:

```bash
cd /opt/CasettaFit/app && deploy/deploy.sh
```

It asks for the sudo password once, prints a numbered line per stage, and ends with `Live: <release>`:

1. **Building**: a release from `git archive HEAD`, its own `.venv` (Python 3.10, `app/requirements.txt`),
   and the tests inside it. If they fail, the release is deleted and nothing has changed.
2. **System files**: `sudo <release>/deploy/install.sh` (below). If `nginx -t` fails, the site is put back,
   and Fit still runs the previous release.
3. **Switching**: stops `casettafit`, copies the database online to `data/before-deploy.db` (checked with
   `PRAGMA integrity_check`), runs `flask db upgrade` as `casettafit`, points `current` at the release, and
   starts `casettafit` and the backup timer. Fit is down for those few seconds.
4. **Health check**: `/healthz` through the socket, as a local caller, for up to 45 s, until `db` is `ok`.
   Healthy: the 4 newest releases are kept. Not healthy, or a failed migration: the database copy and the
   previous release go back, and it says so. A late backup alone doesn't make it go back.

**System files change only through `deploy/`.** The units (`casettafit.service`,
`casettafit-backup.service`, `casettafit-backup.timer`) and the Nginx site (`nginx-casettafit.conf`) in the
repo are the installed ones. `install.sh` installs each one that differs and prints the difference first,
reloads systemd only when a unit changed, and reloads Nginx only when the site changed and `nginx -t`
passes. Never edit `/etc/systemd/system/casettafit*` or `/etc/nginx/sites-available/casettafit` by hand; a
change is a commit. The settings file (`/etc/casettafit/casettafit.env`) is the one exception: it is
created once and never read or overwritten, so a new setting is added with `sudoedit`, and its name goes
into `deploy/casettafit.env.example`.

### New server

```bash
sudo deploy/install.sh   # user, folders, settings file with a new SECRET_KEY, units, Nginx site
deploy/deploy.sh
sudo systemctl start casettafit-backup.service   # the first backup, instead of waiting for 04:15
```

Get the certificate before the first `install.sh`, without letting certbot edit the site
(`certbot certonly --nginx -d fit.casettacloud.com`): the repo's site already has the certificate lines.

## Service and logs

```bash
systemctl status casettafit
journalctl -u casettafit -n 100 --no-pager     # the app's log (stdout only)
journalctl -u casettafit-backup -n 20 --no-pager
systemctl list-timers casettafit-backup.timer
readlink /opt/CasettaFit/current     # the live release
```

Each app log line is `<time> <LEVEL> <logger> request=<id>: <message>`. The ID is the request's
`X-Request-ID`, set by Nginx and sent back in the response, so one request can be followed from
Nginx's log to the app's. Health and metrics: see "Casetta Ops".

## Casetta Ops

Casetta Ops watches Fit by the Casetta app contract, version 2. `app/casetta_ops.py` and
`app/static/js/ops-beacon.js` are copies of Ops' originals (`client/` in Casetta Ops). **Never edit them
here**: a change goes into Ops' original, and every app gets the new copy. `create_app` wires them up
with Fit's event list (`OPS_EVENTS` in `app/__init__.py`), its database and its uploads.

- **`GET /healthz`**, no sign-in: 200 `{"status": "ok"}` or 503 `{"status": "fail"}`, `Cache-Control: no-store`.
  A caller whose `X-Real-IP` is loopback also gets `db` (a real query), `backup` (the newest backup is under
  36 hours old; only when `CASETTA_BACKUP_DIR` is set) and `version` (`app/version.py`). Cached 15 s.
- **`GET /metrics`**, Prometheus text, for loopback callers only; anyone else gets 404, from Nginx and the
  app. Database and WAL size, last write, the last integrity check, the newest backup, uploads size and
  the event totals below. No metric counts people.
- **Request ID**: Nginx sets `X-Request-ID` on every request it passes on; the app logs it and sends it back.
- **Page timer**: `ops-beacon.js`, loaded by `base.html`, posts the seconds a page was on screen to
  `/_ops/b`, which Nginx's `casettaops.conf` snippet answers (the app never sees it).
- **Backups**: `flask backup`, nightly from `casettafit-backup.timer`. SQLite's online backup, checked with
  `PRAGMA integrity_check`, plus uploads, into `/opt/CasettaFit/backups/`. 14 kept. `data/before-deploy.db`
  is separate: the copy each deploy takes just before migrating.

### Events

Running totals in the `ops_counters` table (migration `a1c3e5f7b9d2`), each counted in the same transaction
as the event itself with `count_event(db.session, name)`. Every event in the list is reported, from 0.

| Event | Counted when |
|---|---|
| `sign_in` | someone signs in |
| `sign_in_failed` | a sign-in is refused: unknown name, wrong password, or a deactivated account |
| `program_scheduled` | a program is put on the calendar (a refused, conflicting one isn't counted) |
| `workout_started` | a new workout session starts, from the calendar or standalone (not when one is resumed) |
| `set_logged` | a new set is logged in a live workout (correcting a logged set isn't counted) |
| `workout_completed` | a workout session is finished (once, even if the page sends it again) |

To add one: add its name to `OPS_EVENTS`, call `count_event` where it happens, add a test in
`app/tests/test_events.py` and a row here.

Pages that call the server on a timer, which aren't page views: `/workout/api/session/<id>/update-duration`
(every 10 s during a live workout), `/sw.js` (the service worker's update check, every 60 s) and `/_ops/b`.

## Development and tests

```bash
python3.10 -m venv .venv && .venv/bin/pip install -r app/requirements.txt
.venv/bin/python -m unittest discover -s app/tests -t . -v
```

The tests use a temporary database, never the live one.

## Tech Stack

- **Backend**: Flask (Python)
- **Database**: SQLite with SQLAlchemy ORM
- **Frontend**: Bootstrap 5, Vanilla JavaScript
- **Server**: Gunicorn + NGINX
- **Deployment**: Systemd service management

## Mobile Support

CasettaFit is fully responsive with dedicated mobile views:
- One-at-a-time set logging for focused workouts
- Large touch targets for gym use
- Landscape mode optimization
- Works offline once loaded (PWA-ready)

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request. For major changes, please open an issue first to discuss what you would like to change.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Built for home gym enthusiasts who value data privacy
- Inspired by the need for a self-hosted fitness tracking solution
- Thanks to all contributors and users!

## Support

If you encounter any issues or have questions:
- Open an issue on GitHub
- Check existing issues for solutions

## Roadmap

Future features planned:
- [ ] Export workout data (CSV, JSON)
- [ ] Progressive overload calculator
- [ ] Exercise instruction videos/images


---


