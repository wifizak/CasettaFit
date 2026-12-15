"""Health page for monitoring tools: GET /healthz.

Everyone gets {"status": "ok"} (200) or {"status": "fail"} (503).
A caller on this machine also gets "db" and "version".

"On this machine" is decided only from the X-Real-IP header, which Nginx sets
from the client's address. request.remote_addr is empty behind the Unix
socket, so it is not used. A missing or invalid header means "outside".

The page needs no sign-in, sets no cookie and never touches the session.
"""
import ipaddress

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import text

from app import db
from app.version import VERSION

bp = Blueprint('health', __name__)


def _caller_is_local():
    """True only if X-Real-IP is a loopback address (127.0.0.0/8 or ::1)."""
    value = request.headers.get('X-Real-IP')
    if not value:
        return False
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _database_ok():
    """Run real, read-only queries through SQLAlchemy.

    SELECT 1 proves the connection works. SQLite can answer it without
    reading the database file, so a one-row read of the users table also
    checks that the real database is there. No row data is returned.
    """
    try:
        db.session.execute(text('SELECT 1')).scalar()
        db.session.execute(text('SELECT 1 FROM users LIMIT 1')).all()
        return True
    except Exception:
        current_app.logger.exception('Health check: database query failed')
        try:
            db.session.rollback()
        except Exception:
            pass
        return False


@bp.route('/healthz', methods=['GET'])
def healthz():
    db_ok = _database_ok()

    body = {'status': 'ok' if db_ok else 'fail'}
    if _caller_is_local():
        body['db'] = 'ok' if db_ok else 'fail'
        body['version'] = VERSION

    response = jsonify(body)
    response.status_code = 200 if db_ok else 503
    response.headers['Cache-Control'] = 'no-store'
    return response
