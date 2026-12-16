"""Casetta Ops through Fit's app factory: /healthz, /metrics and the request ID.

casetta_ops.py itself is tested in Casetta Ops. These tests check that Fit wires it up: the right
database, uploads and backup folder, its event list, and that the pages answer as the contract says.

Run from the repo root:
    .venv/bin/python -m unittest discover -s app/tests -t . -v

Every test uses a temporary database, never the live one.
"""
import os
import re
import tempfile
import unittest
from unittest import mock

from app import OPS_EVENTS, create_app, db
from app.config import DevelopmentConfig, config
from app.models import User
from app.version import VERSION

OUTSIDE = '203.0.113.9'
METRICS = (
    'casetta_build_info',
    'casetta_db_size_bytes',
    'casetta_db_wal_size_bytes',
    'casetta_db_last_write_timestamp_seconds',
    'casetta_db_integrity_check_timestamp_seconds',
    'casetta_db_integrity_check_ok',
    'casetta_backup_last_success_timestamp_seconds',
    'casetta_backup_last_size_bytes',
    'casetta_uploads_size_bytes',
    'casetta_events_total',
)


def make_app(folder, backups=True, name='ops-test'):
    """A Fit app on a temporary database, uploads folder and (optionally) backup folder."""

    class _Config(DevelopmentConfig):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(folder, 'test.db')
        UPLOAD_FOLDER = os.path.join(folder, 'uploads')
        CASETTA_BACKUP_DIR = os.path.join(folder, 'backups') if backups else None

    with mock.patch.dict(config, {name: _Config}):
        app = create_app(name)
    # Refuse to run against anything but the temporary database.
    if app.config['CASETTA_DATABASE'] != os.path.join(folder, 'test.db'):
        raise RuntimeError('Tests are not using the temporary database')
    return app


class _OpsCase(unittest.TestCase):
    backups = True

    def setUp(self):
        # casetta_ops caches answers for 15 s; each test needs a fresh one.
        patcher = mock.patch('app.casetta_ops.CACHE_SECONDS', 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory(prefix='casettafit-ops-')
        self.addCleanup(self.tmp.cleanup)
        self.app = make_app(self.tmp.name, backups=self.backups)
        os.makedirs(self.app.config['UPLOAD_FOLDER'])
        with self.app.app_context():
            db.create_all()
        self.addCleanup(self._drop)
        self.client = self.app.test_client()

    def _drop(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def get(self, path, real_ip=None, **kwargs):
        headers = kwargs.pop('headers', {})
        if real_ip is not None:
            headers['X-Real-IP'] = real_ip
        return self.client.get(path, headers=headers, **kwargs)

    def backup(self):
        result = self.app.test_cli_runner().invoke(args=['backup'])
        self.assertEqual(result.exit_code, 0, result.output)


class SettingsTests(_OpsCase):

    def test_ops_uses_the_apps_own_database_uploads_and_version(self):
        self.assertEqual(self.app.config['CASETTA_DATABASE'], os.path.join(self.tmp.name, 'test.db'))
        self.assertEqual(self.app.config['CASETTA_UPLOAD_DIR'], self.app.config['UPLOAD_FOLDER'])
        self.assertEqual(self.app.config['CASETTA_BACKUP_DIR'], os.path.join(self.tmp.name, 'backups'))
        self.assertEqual(self.app.config['CASETTA_VERSION'], VERSION)

    def test_flask_backup_writes_a_backup_with_the_database_and_uploads(self):
        import tarfile
        with open(os.path.join(self.app.config['UPLOAD_FOLDER'], 'pic.png'), 'wb') as f:
            f.write(b'png')
        self.backup()
        folder = self.app.config['CASETTA_BACKUP_DIR']
        names = sorted(os.listdir(folder))
        self.assertEqual(len([n for n in names if n.startswith('backup-')]), 1)
        self.assertIn('integrity.json', names)
        archive = next(n for n in names if n.startswith('backup-'))
        with tarfile.open(os.path.join(folder, archive)) as tar:
            members = tar.getnames()
        self.assertIn('db.sqlite3', members)
        self.assertIn('uploads/pic.png', members)


class HealthzTests(_OpsCase):

    def assert_common(self, response):
        self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        self.assertEqual(response.headers.getlist('Set-Cookie'), [])
        self.assertEqual(response.mimetype, 'application/json')

    def test_no_backup_yet_fails(self):
        response = self.get('/healthz', real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(),
                         {'status': 'fail', 'db': 'ok', 'backup': 'none yet', 'version': VERSION})
        self.assert_common(response)

    def test_working_local_caller_gets_every_part(self):
        self.backup()
        for address in ('127.0.0.1', '::1'):
            with self.subTest(address=address):
                response = self.get('/healthz', real_ip=address)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json(),
                                 {'status': 'ok', 'db': 'ok', 'backup': 'ok', 'version': VERSION})
                self.assert_common(response)

    def test_outside_caller_gets_status_only(self):
        self.backup()
        for address in (OUTSIDE, '172.31.10.22', '10.0.0.5', '2001:db8::1', 'garbage'):
            with self.subTest(address=address):
                response = self.get('/healthz', real_ip=address)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json(), {'status': 'ok'})
                self.assert_common(response)
        # A failure also gives the outside caller nothing but the status.
        os.remove(self.app.config['CASETTA_DATABASE'])
        with self.assertLogs('app.casetta_ops', level='WARNING'):
            response = self.get('/healthz', real_ip=OUTSIDE)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {'status': 'fail'})

    def test_missing_database_fails_without_naming_the_path(self):
        self.backup()
        os.remove(self.app.config['CASETTA_DATABASE'])
        with self.assertLogs('app.casetta_ops', level='WARNING'):
            response = self.get('/healthz', real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 503)
        body = response.get_json()
        self.assertEqual(body['status'], 'fail')
        self.assertTrue(body['db'].startswith('error: '))
        self.assertNotIn(self.tmp.name, response.get_data(as_text=True))

    def test_no_sign_in_needed(self):
        self.assertEqual(self.client.get('/').status_code, 302)  # the rest of the app asks for it
        response = self.get('/healthz', real_ip=OUTSIDE)
        self.assertIsNone(response.headers.get('Location'))
        self.assertIn(response.status_code, (200, 503))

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
        self.assert_common(self.get('/healthz', real_ip=OUTSIDE))

    def test_get_only_and_no_trailing_slash(self):
        self.assertEqual(self.client.post('/healthz').status_code, 405)
        self.assertEqual(self.client.get('/healthz/').status_code, 404)


class HealthzWithoutBackupFolderTests(_OpsCase):
    """Until CASETTA_BACKUP_DIR is set (the switch), /healthz has no backup part."""
    backups = False

    def test_db_only(self):
        response = self.get('/healthz', real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {'status': 'ok', 'db': 'ok', 'version': VERSION})


class MetricsTests(_OpsCase):

    def test_local_caller_gets_every_metric(self):
        self.backup()
        response = self.get('/metrics', real_ip='127.0.0.1')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Content-Type'], 'text/plain; version=0.0.4; charset=utf-8')
        self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        text = response.get_data(as_text=True)
        for name in METRICS:
            with self.subTest(metric=name):
                self.assertIn(f'# HELP {name} ', text)
                self.assertIn(f'# TYPE {name} ', text)
        self.assertIn(f'casetta_build_info{{version="{VERSION}"}} 1', text)
        self.assertIn('casetta_db_integrity_check_ok{db="main"} 1', text)

    def test_every_event_is_reported_from_zero(self):
        text = self.get('/metrics', real_ip='127.0.0.1').get_data(as_text=True)
        reported = re.findall(r'^casetta_events_total\{event="([a-z_]+)"\} (\d+)$', text, re.M)
        self.assertEqual(reported, [(name, '0') for name in OPS_EVENTS])

    def test_no_counts_of_people(self):
        text = self.get('/metrics', real_ip='127.0.0.1').get_data(as_text=True)
        for word in ('user', 'account', 'member', 'profile'):
            self.assertNotIn(word, text.lower())

    def test_outside_caller_gets_404(self):
        for address in (OUTSIDE, '172.31.10.22', 'garbage'):
            with self.subTest(address=address):
                self.assertEqual(self.get('/metrics', real_ip=address).status_code, 404)


class RequestIdTests(_OpsCase):

    def test_a_valid_id_from_nginx_is_sent_back(self):
        given = '0123456789abcdef0123456789abcdef'
        response = self.get('/auth/login', headers={'X-Request-ID': given})
        self.assertEqual(response.headers['X-Request-ID'], given)

    def test_an_invalid_id_is_replaced(self):
        for given in ('', 'not-an-id', '0123456789ABCDEF0123456789ABCDEF', 'a' * 33):
            with self.subTest(given=given):
                response = self.get('/auth/login', headers={'X-Request-ID': given})
                answer = response.headers['X-Request-ID']
                self.assertRegex(answer, r'^[0-9a-f]{32}$')
                self.assertNotEqual(answer, given)


if __name__ == '__main__':
    unittest.main()
