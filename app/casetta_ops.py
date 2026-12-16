"""The app side of the Casetta app contract, version 2.

Copy this file unchanged into the app's package as `casetta_ops.py`. Casetta Ops keeps the
original, in `client/`; a contract change ships as a new copy of this file. It needs only Flask
and the standard library, and runs on Python 3.10 and later.

    from .casetta_ops import CasettaOps, configure_logging

    configure_logging()
    ops = CasettaOps(events=("sign_in", "sign_in_failed", "board_created"))

    def create_app():
        app = Flask(__name__)
        app.config.from_mapping(
            CASETTA_VERSION=VERSION,  # the running release
            CASETTA_DATABASE=os.environ["CASETTA_DATABASE"],  # /opt/<App>/data/<app>.db
            CASETTA_BACKUP_DIR=os.environ["CASETTA_BACKUP_DIR"],  # /opt/<App>/backups
            CASETTA_UPLOAD_DIR=os.environ.get("CASETTA_UPLOAD_DIR"),  # /opt/<App>/uploads
        )
        ops.init_app(app)

That gives the app `/healthz`, `/metrics`, request IDs, the log format and `flask backup`.
Count an event in the same transaction as the event itself:

    count_event(db.session, "board_created")   # or a sqlite3 connection

The app's own migrations create the table, with `OPS_COUNTERS_DDL`.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
from flask import Flask, Response, abort, current_app, g, has_request_context, jsonify, request
from flask.cli import with_appcontext

CONTRACT_VERSION = 2

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s request=%(request_id)s: %(message)s"
OPS_COUNTERS_DDL = (
    "CREATE TABLE IF NOT EXISTS ops_counters (event TEXT PRIMARY KEY, total INTEGER NOT NULL)"
)
COUNT_SQL = (
    "INSERT INTO ops_counters (event, total) VALUES (:event, 1)"
    " ON CONFLICT (event) DO UPDATE SET total = total + 1"
)

BACKUP_GLOB = "backup-*.tar.gz"
INTEGRITY_FILE = "integrity.json"
BACKUP_LATE = 36 * 3600
CACHE_SECONDS = 15
CHECK_TIMEOUT = 2

_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_NAME = re.compile(r"[a-z][a-z0-9_]*")

log = logging.getLogger(__name__)

# A check answers None (or "ok") when the part works, else a short reason.
# It never names people or paths.
Check = Callable[[], str | None]


# --- logs and request IDs (contract rules 3 and 6) ---


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = g.get("request_id", "-") if has_request_context() else "-"
        return True


def configure_logging(level: int | str = logging.INFO) -> None:
    """Send every log line to stdout, for journald, in the contract's format."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handler.addFilter(_RequestIdFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def request_id() -> str:
    """This request's ID, or `-` outside a request."""
    return g.get("request_id", "-") if has_request_context() else "-"


def _begin_request() -> None:
    given = request.headers.get("X-Request-ID", "")
    g.request_id = given if _REQUEST_ID.fullmatch(given) else secrets.token_hex(16)


def _end_request(response: Response) -> Response:
    response.headers["X-Request-ID"] = request_id()
    return response


def is_local() -> bool:
    """True for a caller on this server.

    Nginx passes the caller as X-Real-IP; behind it, every socket address is Nginx's.
    """
    address = request.headers.get("X-Real-IP") or request.remote_addr or ""
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


# --- events (rule 2) ---


def count_event(connection: Any, event: str) -> None:
    """Add one to an event's running total, inside the caller's transaction.

    `connection` is a SQLAlchemy session or connection, or a sqlite3 connection.
    """
    if not _NAME.fullmatch(event):
        raise ValueError(f"event names are snake_case: {event!r}")
    if isinstance(connection, sqlite3.Connection):
        connection.execute(COUNT_SQL, {"event": event})
        return
    from sqlalchemy import text

    connection.execute(text(COUNT_SQL), {"event": event})


# --- files ---


def _open(database: str | os.PathLike[str]) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=CHECK_TIMEOUT)


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return None


def newest_backup(folder: str | os.PathLike[str]) -> Path | None:
    """The newest complete backup. Unfinished ones have a different name, so they never count."""
    backups = sorted(Path(folder).glob(BACKUP_GLOB))
    return backups[-1] if backups else None


def folder_size(folder: str | os.PathLike[str]) -> int:
    return sum(path.stat().st_size for path in Path(folder).rglob("*") if path.is_file())


def read_integrity(folder: str | os.PathLike[str]) -> dict[str, Any] | None:
    try:
        return json.loads((Path(folder) / INTEGRITY_FILE).read_text())
    except (FileNotFoundError, ValueError):
        return None


# --- backups (rule 8) ---


def run_backup(database: str, folder: str, uploads: str | None = None, keep: int = 14) -> Path:
    """Back up the database (SQLite's online backup), check the copy, add uploads, keep `keep`.

    Raises on any failure, so `flask backup` exits non-zero.
    """
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    final = target / f"backup-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory(dir=target, prefix=".work-") as work:
        copy = Path(work) / "db.sqlite3"
        source = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        destination = sqlite3.connect(copy)
        try:
            source.backup(destination)
            answer = destination.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            destination.close()
            source.close()
        record = {"finished": time.time(), "ok": answer == "ok"}
        _write_atomic(target / INTEGRITY_FILE, json.dumps(record))
        if answer != "ok":
            raise RuntimeError(f"integrity_check: {answer}")
        partial = Path(work) / "backup.tar.gz"
        with tarfile.open(partial, "w:gz") as archive:
            archive.add(copy, arcname="db.sqlite3")
            if uploads and Path(uploads).is_dir():
                archive.add(uploads, arcname="uploads")
        partial.replace(final)
    for old in sorted(target.glob(BACKUP_GLOB))[:-keep]:
        old.unlink()
    return final


def _write_atomic(path: Path, text: str) -> None:
    partial = path.with_name(f".{path.name}.tmp")
    partial.write_text(text)
    partial.replace(path)


# --- the Prometheus text format, version 0.0.4 ---


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


class _Metrics:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(
        self,
        name: str,
        kind: str,
        help_text: str,
        samples: Iterable[tuple[Mapping[str, str], float]],
    ) -> None:
        samples = list(samples)
        if not samples:
            return
        self.lines += [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"]
        for labels, value in samples:
            inner = ",".join(f'{key}="{_escape(str(val))}"' for key, val in labels.items())
            number = repr(float(value)) if isinstance(value, float) else str(int(value))
            self.lines.append(f"{name}{{{inner}}} {number}" if inner else f"{name} {number}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# --- the extension ---


class CasettaOps:
    """`/healthz`, `/metrics`, request IDs and `flask backup`, the same in every Casetta app.

    events: every event name the app counts, a fixed list (rule 2). Each is reported, 0 until
        it first happens.
    totals: optional; events already stored elsewhere in the app's database.
        Returns {event: running total}.
    checks: optional; health parts beyond `db` and `backup`, such as `worker` or `mcp`.
    queues: optional; returns {queue: items waiting}.
    stores: optional; stores that aren't the SQLite file (Elasticsearch).
        Returns {db: (size in bytes, last write as unix time)}.
    """

    def __init__(
        self,
        app: Flask | None = None,
        *,
        events: Iterable[str] = (),
        totals: Callable[[], Mapping[str, int]] | None = None,
        checks: Mapping[str, Check] | None = None,
        queues: Callable[[], Mapping[str, int]] | None = None,
        stores: Callable[[], Mapping[str, tuple[int, float]]] | None = None,
    ) -> None:
        self.events = tuple(events)
        for name in self.events:
            if not _NAME.fullmatch(name):
                raise ValueError(f"event names are snake_case: {name!r}")
        self.totals = totals
        self.checks = dict(checks or {})
        self.queues = queues
        self.stores = stores
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        if app is not None:
            self.init_app(app)

    def init_app(self, app: Flask) -> None:
        app.config.setdefault("CASETTA_VERSION", "unknown")
        app.config.setdefault("CASETTA_DATABASE", None)
        app.config.setdefault("CASETTA_BACKUP_DIR", None)
        app.config.setdefault("CASETTA_UPLOAD_DIR", None)
        app.config.setdefault("CASETTA_BACKUP_KEEP", 14)
        app.before_request(_begin_request)
        app.after_request(_end_request)
        app.add_url_rule("/healthz", "casetta_healthz", self._healthz)
        app.add_url_rule("/metrics", "casetta_metrics", self._metrics)
        app.cli.add_command(self._backup_command())
        app.extensions["casetta_ops"] = self

    def _cached(self, key: str, make: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < CACHE_SECONDS:
                return hit[1]
        value = make()
        with self._lock:
            self._cache[key] = (now, value)
        return value

    # /healthz (rule 1)

    def health(self) -> dict[str, str]:
        config = current_app.config
        parts: dict[str, Check] = {}
        if config["CASETTA_DATABASE"]:
            parts["db"] = lambda: self._check_db(config["CASETTA_DATABASE"])
        if config["CASETTA_BACKUP_DIR"]:
            parts["backup"] = lambda: self._check_backup(config["CASETTA_BACKUP_DIR"])
        parts.update(self.checks)
        answer = {}
        for name, check in parts.items():
            try:
                answer[name] = check() or "ok"
            except Exception as error:  # a part that raises fails: say what kind, no details
                log.warning("health part %s failed", name, exc_info=True)
                answer[name] = f"error: {type(error).__name__}"
        status = "ok" if all(value == "ok" for value in answer.values()) else "fail"
        return {"status": status, **answer, "version": str(config["CASETTA_VERSION"])}

    @staticmethod
    def _check_db(database: str) -> str | None:
        connection = _open(database)
        try:
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            connection.close()
        return None

    @staticmethod
    def _check_backup(folder: str) -> str | None:
        newest = newest_backup(folder)
        if newest is None:
            return "none yet"
        age = time.time() - newest.stat().st_mtime
        return f"late: {age / 3600:.0f} hours" if age > BACKUP_LATE else None

    def _healthz(self) -> tuple[Response, int]:
        answer = self._cached("health", self.health)
        code = 200 if answer["status"] == "ok" else 503
        body = answer if is_local() else {"status": answer["status"]}
        response = jsonify(body)
        response.headers["Cache-Control"] = "no-store"
        return response, code

    # /metrics (rule 2)

    def metrics(self) -> str:
        config = current_app.config
        out = _Metrics()
        version = str(config["CASETTA_VERSION"])
        out.add("casetta_build_info", "gauge", "The running release.", [({"version": version}, 1)])

        sizes: dict[str, tuple[int, float]] = {}
        wal: dict[str, int] = {}
        integrity: dict[str, dict[str, Any]] = {}
        database = config["CASETTA_DATABASE"]
        if database:
            main = Path(database)
            wal_file = main.with_name(main.name + "-wal")
            last_write = max(filter(None, (_mtime(main), _mtime(wal_file))))
            sizes["main"] = (main.stat().st_size, last_write)
            wal["main"] = wal_file.stat().st_size if wal_file.exists() else 0
        if self.stores:
            sizes.update(self.stores())
        backups = config["CASETTA_BACKUP_DIR"]
        if backups and database:
            record = read_integrity(backups)
            if record:
                integrity["main"] = record

        out.add(
            "casetta_db_size_bytes",
            "gauge",
            "Size of the database.",
            [({"db": k}, v[0]) for k, v in sizes.items()],
        )
        out.add(
            "casetta_db_wal_size_bytes",
            "gauge",
            "Size of its WAL file.",
            [({"db": k}, v) for k, v in wal.items()],
        )
        out.add(
            "casetta_db_last_write_timestamp_seconds",
            "gauge",
            "Unix time of the newest change.",
            [({"db": k}, v[1]) for k, v in sizes.items()],
        )
        out.add(
            "casetta_db_integrity_check_timestamp_seconds",
            "gauge",
            "Unix time the last integrity check finished.",
            [({"db": k}, float(v["finished"])) for k, v in integrity.items()],
        )
        out.add(
            "casetta_db_integrity_check_ok",
            "gauge",
            "1 when the last integrity check answered ok.",
            [({"db": k}, 1 if v["ok"] else 0) for k, v in integrity.items()],
        )

        if backups:
            newest = newest_backup(backups)
            if newest:
                stat = newest.stat()
                out.add(
                    "casetta_backup_last_success_timestamp_seconds",
                    "gauge",
                    "Unix time the newest complete backup was written.",
                    [({}, stat.st_mtime)],
                )
                out.add(
                    "casetta_backup_last_size_bytes",
                    "gauge",
                    "Size of the newest backup.",
                    [({}, stat.st_size)],
                )
        uploads = config["CASETTA_UPLOAD_DIR"]
        if uploads:
            out.add(
                "casetta_uploads_size_bytes",
                "gauge",
                "Total size of uploaded files.",
                [({}, folder_size(uploads))],
            )

        totals = dict.fromkeys(self.events, 0)
        if database and self.events:
            totals.update(self._counted(database))
        if self.totals:
            totals.update(self.totals())
        out.add(
            "casetta_events_total",
            "counter",
            "Running total of each kind of event.",
            [({"event": name}, totals[name]) for name in self.events],
        )
        if self.queues:
            out.add(
                "casetta_queue_depth",
                "gauge",
                "Items waiting.",
                [({"queue": k}, v) for k, v in self.queues().items()],
            )
        return out.text()

    def _counted(self, database: str) -> dict[str, int]:
        connection = _open(database)
        try:
            rows = connection.execute("SELECT event, total FROM ops_counters").fetchall()
        finally:
            connection.close()
        return {event: total for event, total in rows if event in self.events}

    def _metrics(self) -> Response:
        if not is_local():
            abort(404)
        text = self._cached("metrics", self.metrics)
        response = Response(text, content_type="text/plain; version=0.0.4; charset=utf-8")
        response.headers["Cache-Control"] = "no-store"
        return response

    # flask backup (rule 8)

    @staticmethod
    def _backup_command() -> click.Command:
        @click.command("backup")
        @with_appcontext
        def backup() -> None:
            """Back up the database and uploads, and check the copy."""
            config = current_app.config
            if not config["CASETTA_DATABASE"] or not config["CASETTA_BACKUP_DIR"]:
                raise click.ClickException("CASETTA_DATABASE and CASETTA_BACKUP_DIR must be set")
            try:
                path = run_backup(
                    config["CASETTA_DATABASE"],
                    config["CASETTA_BACKUP_DIR"],
                    config["CASETTA_UPLOAD_DIR"],
                    int(config["CASETTA_BACKUP_KEEP"]),
                )
            except Exception as error:
                log.exception("backup failed")
                raise click.ClickException(f"backup failed: {type(error).__name__}") from error
            log.info("backup written: %s", path.name)

        return backup
