"""Casetta Ops events: each is counted, once, where it happens; and the migration makes the table.

Run from the repo root:
    .venv/bin/python -m unittest discover -s app/tests -t . -v

Every test uses a temporary database, never the live one.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from sqlalchemy import text

from app import OPS_EVENTS, create_app, db
from app.config import DevelopmentConfig, config
from app.models import MasterExercise, Program, ProgramDay, ProgramWeek, User, UserProfile

PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(PACKAGE_DIR)


class EventTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='casettafit-events-')
        cls.database = os.path.join(cls.tmp.name, 'test.db')

        class _Config(DevelopmentConfig):
            TESTING = True
            WTF_CSRF_ENABLED = False
            SQLALCHEMY_DATABASE_URI = 'sqlite:///' + cls.database
            UPLOAD_FOLDER = os.path.join(cls.tmp.name, 'uploads')

        with mock.patch.dict(config, {'events-test': _Config}):
            cls.app = create_app('events-test')
        if cls.app.config['CASETTA_DATABASE'] != cls.database:
            raise RuntimeError('Tests are not using the temporary database')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        with self.app.app_context():
            db.create_all()
            user = User(username='lifter')
            user.set_password('secret1')
            db.session.add(user)
            db.session.flush()
            db.session.add(UserProfile(user_id=user.id))
            self.exercise_id = self._add(MasterExercise(name='Squat', created_by=user.id)).id
            program = self._add(Program(name='Strength', created_by=user.id))
            week = self._add(ProgramWeek(program_id=program.id, week_number=1))
            self.program_id = program.id
            self.program_day_id = self._add(ProgramDay(week_id=week.id, day_number=1)).id
            db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    @staticmethod
    def _add(row):
        db.session.add(row)
        db.session.flush()
        return row

    def totals(self):
        """Every event's running total, straight from ops_counters (as /metrics reads it)."""
        with self.app.app_context():
            rows = db.session.execute(text('SELECT event, total FROM ops_counters')).all()
        return {event: total for event, total in rows}

    def assert_totals(self, **expected):
        self.assertEqual(self.totals(), expected)

    def sign_in(self, username='lifter', password='secret1'):
        return self.client.post('/auth/login', data={'username': username, 'password': password})

    def start_standalone(self):
        response = self.client.get('/workout/start-standalone')
        self.assertEqual(response.status_code, 302)
        return int(response.headers['Location'].rstrip('/').rsplit('/', 1)[1])

    def log_set(self, session_id, set_number, reps=5):
        return self.client.post(f'/workout/api/session/{session_id}/log-set',
                                json={'exercise_id': self.exercise_id, 'set_number': set_number,
                                      'reps': reps, 'weight': 100})

    def schedule(self, **extra):
        return self.client.post('/calendar/schedule', json={
            'program_id': self.program_id,
            'mappings': [{'calendar_date': (date.today() + timedelta(days=1)).isoformat(),
                          'program_day_id': self.program_day_id}],
            **extra})

    # --- the list ---------------------------------------------------------

    def test_event_names_are_fixed_and_snake_case(self):
        self.assertIn('sign_in', OPS_EVENTS)
        self.assertIn('sign_in_failed', OPS_EVENTS)
        for name in OPS_EVENTS:
            self.assertRegex(name, r'^[a-z][a-z0-9_]*$')
        self.assertEqual(len(set(OPS_EVENTS)), len(OPS_EVENTS))

    def test_nothing_counted_until_something_happens(self):
        self.client.get('/auth/login')
        self.client.get('/healthz')
        self.assert_totals()

    # --- sign-in ----------------------------------------------------------

    def test_sign_in(self):
        self.assertEqual(self.sign_in().status_code, 302)
        self.assert_totals(sign_in=1)

    def test_sign_in_failed(self):
        self.sign_in(password='wrong')
        self.sign_in(username='nobody')
        with self.app.app_context():
            user = User(username='gone', is_active=False)  # right password, deactivated
            user.set_password('secret1')
            db.session.add(user)
            db.session.commit()
        self.sign_in(username='gone')
        self.assert_totals(sign_in_failed=3)

    def test_an_invalid_form_is_not_a_sign_in_attempt(self):
        self.client.post('/auth/login', data={'username': '', 'password': ''})
        self.assert_totals()

    # --- workouts ---------------------------------------------------------

    def test_program_scheduled(self):
        self.sign_in()
        self.assertTrue(self.schedule().get_json()['success'])
        # Scheduling the same day again is refused as a conflict: not counted.
        self.assertFalse(self.schedule().get_json()['success'])
        self.assert_totals(sign_in=1, program_scheduled=1)

    def test_workout_started_standalone(self):
        self.sign_in()
        self.start_standalone()
        self.assert_totals(sign_in=1, workout_started=1)

    def test_workout_started_from_the_calendar_and_resumed(self):
        self.sign_in()
        self.schedule()
        with self.app.app_context():
            day_id = db.session.execute(text('SELECT id FROM scheduled_days')).scalar_one()
        self.assertEqual(self.client.get(f'/workout/start/{day_id}').status_code, 302)
        # Opening the same day again resumes that workout: not a new one.
        self.assertEqual(self.client.get(f'/workout/start/{day_id}').status_code, 302)
        self.assert_totals(sign_in=1, program_scheduled=1, workout_started=1)

    def test_set_logged_once_per_new_set(self):
        self.sign_in()
        session_id = self.start_standalone()
        self.assertTrue(self.log_set(session_id, 1).get_json()['success'])
        self.assertTrue(self.log_set(session_id, 1, reps=6).get_json()['success'])  # a correction
        self.assertTrue(self.log_set(session_id, 2).get_json()['success'])
        self.assert_totals(sign_in=1, workout_started=1, set_logged=2)

    def test_workout_completed_once(self):
        self.sign_in()
        session_id = self.start_standalone()
        for _ in range(2):  # the page can send it twice
            response = self.client.post(f'/workout/api/session/{session_id}/complete', json={'notes': ''})
            self.assertTrue(response.get_json()['success'])
        self.assert_totals(sign_in=1, workout_started=1, workout_completed=1)

    def test_metrics_report_the_counts(self):
        self.sign_in(password='wrong')
        self.sign_in()
        self.start_standalone()
        with mock.patch('app.casetta_ops.CACHE_SECONDS', 0):
            body = self.client.get('/metrics', headers={'X-Real-IP': '127.0.0.1'}).get_data(as_text=True)
        self.assertIn('casetta_events_total{event="sign_in"} 1', body)
        self.assertIn('casetta_events_total{event="sign_in_failed"} 1', body)
        self.assertIn('casetta_events_total{event="workout_started"} 1', body)
        self.assertIn('casetta_events_total{event="set_logged"} 0', body)


class MigrationTests(unittest.TestCase):
    """The hand-written migration makes ops_counters exactly from OPS_COUNTERS_DDL, and undoes it.

    Run in a separate process: Alembic's env.py reconfigures logging for the whole process.
    """

    def flask_db(self, database, *args):
        env = dict(os.environ, PYTHONPATH=REPO_ROOT, FLASK_APP='wsgi.py',
                   DATABASE_URL='sqlite:///' + database)
        # The app runs from app/ in production (WorkingDirectory), where 'app/migrations' resolves.
        result = subprocess.run([sys.executable, '-m', 'flask', 'db', *args], cwd=PACKAGE_DIR,
                                env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_upgrade_and_downgrade(self):
        from app.casetta_ops import OPS_COUNTERS_DDL
        with tempfile.TemporaryDirectory() as tmp:
            database = os.path.join(tmp, 'migrate.db')
            self.flask_db(database, 'upgrade')
            with sqlite3.connect(database) as connection:
                sql = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name = 'ops_counters'").fetchone()
                version = connection.execute('SELECT version_num FROM alembic_version').fetchone()
            self.assertEqual(sql[0], OPS_COUNTERS_DDL.replace('IF NOT EXISTS ', ''))
            self.assertEqual(version[0], 'a1c3e5f7b9d2')

            self.flask_db(database, 'downgrade', '648f70b60547')
            with sqlite3.connect(database) as connection:
                self.assertIsNone(connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'ops_counters'").fetchone())


if __name__ == '__main__':
    unittest.main()
