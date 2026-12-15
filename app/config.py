import os
from datetime import timedelta

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    """Base configuration"""
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(basedir, 'casettafit.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # File upload limits
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB max file size

    # Where uploaded pictures are kept (gyms/ and profiles/ inside it). They are
    # served at /static/uploads/. Default: app/static/uploads, as before; a
    # release sets CASETTAFIT_UPLOAD_DIR to a folder outside the code.
    UPLOAD_FOLDER = os.environ.get('CASETTAFIT_UPLOAD_DIR') or \
        os.path.join(basedir, 'static', 'uploads')

    # Production log file. Default: app/logs/casettafit.log, as before.
    LOG_FILE = os.environ.get('CASETTAFIT_LOG_FILE') or \
        os.path.join(basedir, 'logs', 'casettafit.log')
    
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
