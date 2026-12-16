import os
from datetime import timedelta

from app.version import VERSION

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    """Base configuration"""
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    # The database file. CASETTA_DATABASE is the shared Casetta name (a path); DATABASE_URL
    # (a SQLAlchemy URL) still wins if set. Default: app/casettafit.db, for development.
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + (os.environ.get('CASETTA_DATABASE') or os.path.join(basedir, 'casettafit.db'))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # File upload limits
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB max file size

    # Where uploaded pictures are kept (gyms/ and profiles/ inside it). They are
    # served at /static/uploads/. Default: app/static/uploads, as before; a
    # release sets CASETTA_UPLOAD_DIR to a folder outside the code. The old name,
    # CASETTAFIT_UPLOAD_DIR, is still read until the settings file drops it.
    UPLOAD_FOLDER = os.environ.get('CASETTA_UPLOAD_DIR') or \
        os.environ.get('CASETTAFIT_UPLOAD_DIR') or \
        os.path.join(basedir, 'static', 'uploads')

    # Casetta Ops (app/casetta_ops.py). create_app sets CASETTA_DATABASE and
    # CASETTA_UPLOAD_DIR from the two settings above, so they can't disagree with what
    # the app uses. Without a backup folder, /healthz has no backup part.
    CASETTA_BACKUP_DIR = os.environ.get('CASETTA_BACKUP_DIR') or None
    CASETTA_VERSION = VERSION
    
    # Session configuration - 8 hour timeout
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    SESSION_COOKIE_SECURE = False  # Set to True in production with HTTPS
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    
    # Pagination
    ITEMS_PER_PAGE = 20
    
    # Default units
    DEFAULT_WEIGHT_UNIT = 'lbs'
    
    # Validation limits
    MAX_SETS = 20
    MIN_SETS = 1
    MAX_REPS = 100
    MIN_REPS = 1
    MAX_NAME_LENGTH = 50


class DevelopmentConfig(Config):
    """Development configuration"""
    DEBUG = True


class ProductionConfig(Config):
    """Production configuration"""
    DEBUG = False
    SESSION_COOKIE_SECURE = True  # Require HTTPS


config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig
}
