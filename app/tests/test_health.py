"""Tests for GET /healthz.

Run from /opt/CasettaFit:
    app/venv/bin/python -m unittest discover -s app/tests -t . -v

Every test uses a temporary SQLite database, never the live one.
"""
import os
import tempfile
import time
import unittest
from unittest import mock

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import create_app, db
from app.config import DevelopmentConfig, config
from app.models import User
from app.version import VERSION

_TMPDIR = tempfile.TemporaryDirectory(prefix='casettafit-test-')
_TEST_DB_URI = 'sqlite:///' + os.path.join(_TMPDIR.name, 'test.db')


class _TestConfig(DevelopmentConfig):
    """Development settings with a temporary database. Lives only in tests."""
    TESTING = True
    SQLALCHEMY_DATABASE_URI = _TEST_DB_URI

SECRET_DB_ERROR = 'disk I/O error at /secret/path/casettafit.db'


def tearDownModule():
    _TMPDIR.cleanup()


class HealthzTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(config, {'healthz-test': _TestConfig}):
            cls.app = create_app('healthz-test')
        # Refuse to run against anything but the temporary database.
        if cls.app.config['SQLALCHEMY_DATABASE_URI'] != _TEST_DB_URI:
            raise RuntimeError('Tests are not using the temporary database')

    def setUp(self):
        with self.app.app_context():
            db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def get(self, real_ip=None, **kwargs):
        headers = {} if real_ip is None else {'X-Real-IP': real_ip}
        return self.client.get('/healthz', headers=headers, **kwargs)

    def assert_common(self, response):
        self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        self.assertEqual(response.headers.getlist('Set-Cookie'), [])
        self.assertEqual(response.mimetype, 'application/json')

    # --- working --------------------------------------------------------

    def test_working(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {'status': 'ok'})
        self.assert_common(response)

    def test_answers_quickly(self):
        start = time.monotonic()
        response = self.get(real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 200)
        self.assertLess(time.monotonic() - start, 2.0)

    # --- database broken ------------------------------------------------

    def test_database_error_gives_503_and_hides_error_text(self):
        failure = OperationalError('SELECT 1', {}, Exception(SECRET_DB_ERROR))
        with mock.patch.object(db.session, 'execute', side_effect=failure), \
                self.assertLogs(self.app.logger, level='ERROR') as logs:
            response = self.get(real_ip='127.0.0.1')

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(),
                         {'status': 'fail', 'db': 'fail', 'version': VERSION})
        self.assertNotIn('secret', response.get_data(as_text=True).lower())
        self.assertNotIn('I/O', response.get_data(as_text=True))
        self.assert_common(response)
        # The error is logged, with its text, for the operator.
        self.assertIn(SECRET_DB_ERROR, '\n'.join(logs.output))

    def test_database_error_outside_caller_gets_status_only(self):
        failure = OperationalError('SELECT 1', {}, Exception(SECRET_DB_ERROR))
        with mock.patch.object(db.session, 'execute', side_effect=failure), \
                self.assertLogs(self.app.logger, level='ERROR'):
            response = self.get(real_ip='203.0.113.9')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {'status': 'fail'})
        self.assert_common(response)

    def test_missing_schema_gives_503(self):
        # A database file with no tables (deleted or replaced) must fail,
        # even though SELECT 1 alone would still succeed.
        with self.app.app_context():
            db.drop_all()
        with self.assertLogs(self.app.logger, level='ERROR'):
            response = self.get(real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['db'], 'fail')

    def test_recovers_after_database_error(self):
        failure = OperationalError('SELECT 1', {}, Exception('boom'))
        with mock.patch.object(db.session, 'execute', side_effect=failure), \
                self.assertLogs(self.app.logger, level='ERROR'):
            self.assertEqual(self.get().status_code, 503)
        self.assertEqual(self.get().status_code, 200)

    # --- outside and local callers --------------------------------------

    def test_outside_caller_gets_status_only(self):
        for address in ('203.0.113.9', '172.31.10.22', '10.0.0.5',
                        '2001:db8::1'):
            with self.subTest(address=address):
                response = self.get(real_ip=address)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json(), {'status': 'ok'})
                self.assert_common(response)

    def test_local_caller_gets_db_and_version(self):
        for address in ('127.0.0.1', '127.1.2.3', '::1'):
            with self.subTest(address=address):
                response = self.get(real_ip=address)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json(),
                                 {'status': 'ok', 'db': 'ok', 'version': VERSION})
                self.assert_common(response)

    def test_remote_addr_is_ignored(self):
        # A loopback socket address without X-Real-IP is still "outside".
        response = self.get(environ_base={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(response.get_json(), {'status': 'ok'})

    # --- missing or invalid X-Real-IP -----------------------------------

    def test_missing_x_real_ip_is_outside(self):
        response = self.get()
        self.assertEqual(response.get_json(), {'status': 'ok'})

    def test_invalid_x_real_ip_is_outside(self):
        for value in ('', ' ', 'localhost', 'garbage', '127.0.0.1 ',
                      '127.0.0.1, 10.0.0.1', '127.0.0.1:5000', '127.0.0.256',
                      '::ffff:127.0.0.1'):
            with self.subTest(value=value):
                response = self.get(real_ip=value)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json(), {'status': 'ok'})

    # --- no sign-in, no session, no side effects ------------------------

    def test_no_sign_in_needed(self):
        # The rest of the app redirects to the login page...
        self.assertEqual(self.client.get('/').status_code, 302)
        # ...but the health page answers directly.
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.headers.get('Location'))

    def test_signed_in_caller_gets_no_cookie(self):
        with self.app.app_context():
            user = User(username='tester')
            user.set_password('pw')
            db.session.add(user)
            db.session.commit()
            user_id = user.id
        with self.client.session_transaction() as session:
            session['_user_id'] = str(user_id)
            session['_fresh'] = True
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {'status': 'ok'})
        self.assert_common(response)

    def test_no_redirect_for_trailing_slash(self):
        self.assertEqual(self.client.get('/healthz/').status_code, 404)

    def test_get_only(self):
        self.assertEqual(self.client.post('/healthz').status_code, 405)

    def test_no_side_effects_on_database(self):
        with self.app.app_context():
            before = db.session.execute(text('SELECT count(*) FROM users')).scalar()
        for _ in range(3):
            self.get(real_ip='127.0.0.1')
        with self.app.app_context():
            after = db.session.execute(text('SELECT count(*) FROM users')).scalar()
        self.assertEqual(before, after)


if __name__ == '__main__':
    unittest.main()
