"""Tests for where the app writes files: the upload folder and the log file.

A release is read-only to the app, so both come from settings. The defaults are
the old in-code paths, so the one-folder layout keeps working unchanged.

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

    def test_log_file_default_is_app_logs(self):
        self.assertEqual(Config.LOG_FILE, os.path.join(PACKAGE_DIR, 'logs', 'casettafit.log'))


class SettingsFromEnvironmentTests(unittest.TestCase):
    """The settings file's variables are read, in a fresh process like Gunicorn's."""

    def test_production_app_uses_configured_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_file = os.path.join(tmp, 'logs', 'casettafit.log')
            env = dict(os.environ,
                       PYTHONPATH=REPO_ROOT,
                       DATABASE_URL='sqlite:///' + os.path.join(tmp, 'db.sqlite'),
                       CASETTAFIT_UPLOAD_DIR=os.path.join(tmp, 'uploads'),
                       CASETTAFIT_LOG_FILE=log_file)
            script = ("from app import create_app\n"
                      "app = create_app('production')\n"
                      "print(app.config['UPLOAD_FOLDER'])\n"
                      "print(app.config['SQLALCHEMY_DATABASE_URI'])\n")
            result = subprocess.run([sys.executable, '-c', script], cwd=tmp, env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.split()
            self.assertEqual(lines[0], os.path.join(tmp, 'uploads'))
            self.assertEqual(lines[1], 'sqlite:///' + os.path.join(tmp, 'db.sqlite'))
            # The log directory is created and the startup line lands in the configured file.
            with open(log_file) as f:
                self.assertIn('CasettaFit startup', f.read())
            # Nothing else was written in the working folder (no db, no uploads, no relative logs).
            self.assertEqual(sorted(os.listdir(tmp)), ['logs'])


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
