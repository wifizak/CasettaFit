"""Tests for where the app reads and writes files: the database, the upload folder, and logs.

A release is read-only to the app, so paths come from settings. The defaults are
the old in-code paths, for development. Logs go only to stdout (journald).

Run from the repo root:
    .venv/bin/python -m unittest discover -s app/tests -t . -v
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from app import create_app, db
from app.config import Config, DevelopmentConfig, config
from app.models import User, UserGym, UserProfile

PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(PACKAGE_DIR)
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32


class DefaultPathsTests(unittest.TestCase):
    """Unset settings give the old paths (cwd was app/ in the old unit)."""

    def test_upload_folder_default_is_app_static_uploads(self):
        self.assertEqual(Config.UPLOAD_FOLDER, os.path.join(PACKAGE_DIR, 'static', 'uploads'))

    def test_no_log_file_setting(self):
        self.assertFalse(hasattr(Config, 'LOG_FILE'))


class SettingsFromEnvironmentTests(unittest.TestCase):
    """The settings file's variables are read, in a fresh process like Gunicorn's."""

    SCRIPT = ("from app import create_app\n"
              "app = create_app('production')\n"
              "for key in ('UPLOAD_FOLDER', 'SQLALCHEMY_DATABASE_URI', 'CASETTA_DATABASE',\n"
              "            'CASETTA_UPLOAD_DIR', 'CASETTA_BACKUP_DIR'):\n"
              "    print('SETTING', key, app.config[key])\n")

    def run_production(self, tmp, **settings):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('CASETTA', 'DATABASE_URL'))}
        env.update(PYTHONPATH=REPO_ROOT, **settings)
        result = subprocess.run([sys.executable, '-c', self.SCRIPT], cwd=tmp, env=env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        found = dict(line.split(' ', 2)[1:] for line in result.stdout.splitlines()
                     if line.startswith('SETTING '))
        return found, result

    def test_casetta_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = os.path.join(tmp, 'data', 'casettafit.db')
            found, result = self.run_production(
                tmp,
                CASETTA_DATABASE=database,
                CASETTA_UPLOAD_DIR=os.path.join(tmp, 'uploads'),
                CASETTA_BACKUP_DIR=os.path.join(tmp, 'backups'))
            self.assertEqual(found['UPLOAD_FOLDER'], os.path.join(tmp, 'uploads'))
            self.assertEqual(found['CASETTA_UPLOAD_DIR'], os.path.join(tmp, 'uploads'))
            self.assertEqual(found['SQLALCHEMY_DATABASE_URI'], 'sqlite:///' + database)
            self.assertEqual(found['CASETTA_DATABASE'], database)
            self.assertEqual(found['CASETTA_BACKUP_DIR'], os.path.join(tmp, 'backups'))
            # Logs go to stdout, in the Casetta format, and nothing is written in the working folder.
            self.assertRegex(result.stdout,
                             r'(?m)^\d{4}-\d\d-\d\d [\d:,]+ INFO app request=-: CasettaFit startup$')
            self.assertEqual(os.listdir(tmp), [])

    def test_old_names_still_work(self):
        # The settings file before the switch: DATABASE_URL and CASETTAFIT_UPLOAD_DIR, no backups.
        with tempfile.TemporaryDirectory() as tmp:
            database = os.path.join(tmp, 'db.sqlite')
            found, _ = self.run_production(
                tmp,
                DATABASE_URL='sqlite:///' + database,
                CASETTAFIT_UPLOAD_DIR=os.path.join(tmp, 'uploads'))
            self.assertEqual(found['UPLOAD_FOLDER'], os.path.join(tmp, 'uploads'))
            self.assertEqual(found['CASETTA_UPLOAD_DIR'], os.path.join(tmp, 'uploads'))
            self.assertEqual(found['CASETTA_DATABASE'], database)
            self.assertEqual(found['CASETTA_BACKUP_DIR'], 'None')


class UploadFolderTests(unittest.TestCase):
    """Every upload route saves to, and deletes from, UPLOAD_FOLDER."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='casettafit-paths-')
        cls.uploads = os.path.join(cls.tmp.name, 'uploads')

        class _Config(DevelopmentConfig):
            TESTING = True
            WTF_CSRF_ENABLED = False
            SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(cls.tmp.name, 'test.db')
            UPLOAD_FOLDER = cls.uploads

        with mock.patch.dict(config, {'paths-test': _Config}):
            cls.app = create_app('paths-test')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        with self.app.app_context():
            db.create_all()
            admin = User(username='admin1', is_admin=True)
            admin.set_password('secret1')
            db.session.add(admin)
            db.session.flush()
            db.session.add(UserProfile(user_id=admin.id))
            db.session.commit()
            self.admin_id = admin.id
        self.client = self.app.test_client()
        response = self.client.post('/auth/login', data={'username': 'admin1', 'password': 'secret1'})
        self.assertEqual(response.status_code, 302)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        shutil.rmtree(self.uploads, ignore_errors=True)

    def files(self, kind):
        folder = os.path.join(self.uploads, kind)
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    @staticmethod
    def picture(name='pic.png'):
        return (io.BytesIO(PNG), name)

    def test_gym_create_saves_to_upload_folder(self):
        response = self.client.post('/gym/create', content_type='multipart/form-data',
                                    data={'name': 'Home', 'picture': self.picture()})
        self.assertEqual(response.status_code, 302)
        saved = self.files('gyms')
        self.assertEqual(len(saved), 1)
        with self.app.app_context():
            gym = UserGym.query.one()
            self.assertEqual(gym.picture_url, '/static/uploads/gyms/' + saved[0])

    def test_gym_edit_replaces_picture_in_the_same_folder(self):
        self.client.post('/gym/create', content_type='multipart/form-data',
                         data={'name': 'Home', 'picture': self.picture()})
        first = self.files('gyms')
        with self.app.app_context():
            gym_id = UserGym.query.one().id
        response = self.client.post(f'/gym/{gym_id}/edit', content_type='multipart/form-data',
                                    data={'name': 'Home', 'picture': self.picture('new.png')})
        self.assertEqual(response.status_code, 302)
        second = self.files('gyms')
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)

    def test_profile_picture_saved_and_removed(self):
        response = self.client.post('/profile/edit', content_type='multipart/form-data',
                                    data={'weight_unit': 'kg', 'profile_picture': self.picture()})
        self.assertEqual(response.status_code, 302)
        saved = self.files('profiles')
        self.assertEqual(len(saved), 1)
        with self.app.app_context():
            self.assertEqual(UserProfile.query.filter_by(user_id=self.admin_id).one().profile_picture, saved[0])

        self.client.post('/profile/remove-picture')
        self.assertEqual(self.files('profiles'), [])

    def test_admin_create_user_picture_saved_to_upload_folder(self):
        response = self.client.post('/admin/users/create', content_type='multipart/form-data',
                                    data={'username': 'newuser', 'password': 'secret12',
                                          'password2': 'secret12', 'profile_picture': self.picture()})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self.files('profiles')), 1)

    def test_nothing_written_inside_the_code(self):
        # The old in-code folders, including the stray app/app/static/uploads the gym bug wrote to.
        code_folders = [os.path.join(PACKAGE_DIR, 'static', 'uploads', 'gyms'),
                        os.path.join(PACKAGE_DIR, 'static', 'uploads', 'profiles'),
                        os.path.join(PACKAGE_DIR, 'app', 'static', 'uploads', 'gyms')]

        def listing():
            return {f: sorted(os.listdir(f)) if os.path.isdir(f) else None for f in code_folders}

        before = listing()
        self.client.post('/gym/create', content_type='multipart/form-data',
                         data={'name': 'Home', 'picture': self.picture()})
        self.client.post('/profile/edit', content_type='multipart/form-data',
                         data={'weight_unit': 'kg', 'profile_picture': self.picture()})
        self.assertEqual(listing(), before)
        self.assertEqual(len(self.files('gyms')), 1)
        self.assertEqual(len(self.files('profiles')), 1)


if __name__ == '__main__':
    unittest.main()
