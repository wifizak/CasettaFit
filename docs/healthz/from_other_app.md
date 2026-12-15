# Making an app easy to monitor

The structure Tally uses (D203, S19.01 to S19.04), written so another app can follow it. It fits
a Flask app behind Nginx and systemd; the idea holds for any web app.

**The rule:** the app offers standard things that any monitoring tool can read, and nothing made
for one product. No script in its pages, no address kept for a tool, no Nginx include, no tool's
name in the code. The tool adapts to the app. If the tool changes, the app doesn't.

## What every app offers

| # | What | Standard part a tool relies on |
| --- | --- | --- |
| 1 | `GET /healthz` | 200 or 503 |
| 2 | Warnings and errors in journald | the level as a word in the line |
| 3 | An Nginx access log of its own | the combined format, response time added last |
| 4 | One systemd unit per part | active or failed; a timer's last result |
| 5 | Dated backup folders | the age of the newest |
| 6 | A "Monitoring" section in the README | where all of this is |

### 1. Health page

- No sign-in, no side effects, `Cache-Control: no-store`.
- 200 and `{"status": "ok"}` when everything works, 503 and `{"status": "fail"}` when anything
  doesn't. Everyone gets this much and no more.
- Callers on the same machine (and signed-in users, if that's easy) also get one key per part,
  `"ok"` or a short reason. Use these names where the part exists: `db`, `worker`, `mcp`,
  `backup`, `version`.
- Decide "same machine" from the address Nginx passes on (`ProxyFix` with one hop, then
  `request.remote_addr`). Behind a Unix socket the socket's own address says nothing.
- `version` is the live release's commit, read from a file the deploy writes. No file, no key: a
  working copy isn't a failure.
- No names, file paths or IDs.
- Give each check inside it a short timeout, and write the total in the README.

An app that has a health page keeps its existing keys. Tally has `auth`, `app`, `huey` and
`households` instead of `db`, because it has several database files and its deploy script reads
the answer.

### 2. Logs in journald

Everything the app logs at WARNING and above goes to stderr, which systemd hands to journald:

    %(asctime)s %(levelname)s [%(process)d] %(name)s: %(message)s

**Check this one by running it; don't assume it.** Tally's docs said errors went to journald, and
they didn't. Python prints a warning or error by itself only while a logger has no handler at
all. Tally had added a file handler, so web errors went only to the file, and warnings, which the
file didn't take, went nowhere. Gunicorn adds no handler for the app's loggers.

The fix is `tally/logs.py`: a `StreamHandler` on the app's logger, added once. Some workers (Huey's
consumer does) put a handler of their own on the root logger, and then every line prints twice;
Tally's handler stays quiet when the root logger has one.

Never log passwords, tokens, query strings or personal content. Look again at every warning that
was invisible before: it's recorded now. With SQLAlchemy, set `hide_parameters=True`, or a
database error prints the row's values.

### 3. Nginx access log

The site has its own `server` block, access log and error log. The format is Nginx's combined one,
field for field, so any tool reads it, with three changes: `$uri` instead of the full request (no
query string), `"-"` in the referrer's place (a referrer carries the last page's query string),
and `$request_time` at the end:

    log_format APP_noquery '$remote_addr - $remote_user [$time_local] '
                           '"$request_method $uri $server_protocol" $status $body_bytes_sent '
                           '"-" "$http_user_agent" $request_time';

Keep the `"-"`. Tally had left the referrer out, and log tools read the browser as the referrer.

If a path itself can hold a secret (a token in a link), that has to be masked here too. Nginx's
error log quotes query strings and can't be told not to: say so in the README.

### 4. Units

One unit each for the web app, the worker and any MCP server, with `Restart=on-failure`, its own
user, and settings from an `EnvironmentFile` outside the repo. The backup is a oneshot service with
a timer. Don't rename units that exist.

### 5. Backups

SQLite's online backup, never a file copy; `PRAGMA integrity_check` on the result; written under a
temporary name and renamed when complete; a fixed number kept; a non-zero exit on any failure. The
health page's `backup` fails past 36 hours.

### 6. README "Monitoring"

Copy the shape of Tally's: the health page and its keys, a suggested timeout, the units, where each
log is and its format, what a tool must mask, where backups land, and any page that reloads or
polls on a timer, with its address and interval, so that it isn't counted as a visit.

## Tests to copy

| Test | Proves |
| --- | --- |
| `tests/integration/test_s19_02_journald.py` | a crash and a warning each reach stderr once, the query string doesn't, and the worker's lines aren't doubled. It runs the app in its own process, because pytest's handlers hide both faults |
| `tests/integration/test_health.py`, `test_s19_01_*` and `test_s15_27_*` | `version` shows here and not to others; others get `status` only |
| `tests/unit/test_log_hygiene.py` | the access log's exact fields |

In the health tests, point the app's `REVISION` file at a temporary path, as `tests/conftest.py`
does. Otherwise they pass in the working copy and fail in a release folder, which has the file.

## Check it on the server after the deploy

    curl -sS --resolve HOST:443:127.0.0.1 https://HOST/healthz   # every key, and version
    curl -sS https://HOST/healthz                                # from another machine: status only
    journalctl -u APP -p info --since -1h | grep -E "WARNING|ERROR"
    tail -1 /var/log/nginx/APP_access.log                        # "-" "browser" 0.123, no "?"
    systemctl list-timers "*backup*"

`deploy.sh` doesn't install the Nginx file. Copy it, run `sudo nginx -t`, then reload Nginx.

## Left out on purpose

- **Time on page.** It needs a script in every page and an address to send to. It measures use,
  not health. An app that wants it should decide that for itself, and own the script and address.
- **Moving an app to another server.** Separate work, with its own list.

## Prompt for another app's agent

    Make this app easy to monitor with any standard tool. Follow
    /opt/casetta-tally/docs/monitoring-pattern.md, and look at Tally's code and the tests it names.
    This app's own CLAUDE.md wins where the two differ. First report, for each of the six parts,
    what this app already does and what is missing; check the logging by running the app and making
    a page fail, not by reading the code. Then add the missing parts with tests. Don't rename
    existing units, health keys or log files, and don't add anything that names or depends on one
    monitoring product. Don't deploy without asking me. Report what changed and any step I must do
    by hand on the server.
