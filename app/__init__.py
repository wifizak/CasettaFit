from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from app.config import config
from app.casetta_ops import CasettaOps, configure_logging
from sqlalchemy import event
from sqlalchemy.engine import Engine, make_url
import json
import logging

# Every event Casetta Ops counts (README "Casetta Ops"). count_event() is called with one
# of these names, in the same transaction as the event. Events only, never people.
OPS_EVENTS = (
    'sign_in',
    'sign_in_failed',
    'program_scheduled',
    'workout_started',
    'set_logged',
    'workout_completed',
)

# Initialize extensions
db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()


# SQLite-specific optimizations
@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_conn, connection_record):
    """Enable SQLite optimizations on each connection"""
    cursor = dbapi_conn.cursor()
    
    # CRITICAL: Enable foreign key constraints (SQLite doesn't enforce by default!)
    cursor.execute("PRAGMA foreign_keys=ON")
    
    # Performance optimizations
    cursor.execute("PRAGMA journal_mode=WAL")  # Write-Ahead Logging for better concurrency
    cursor.execute("PRAGMA synchronous=NORMAL")  # Faster writes with WAL (still safe)
    cursor.execute("PRAGMA cache_size=-64000")  # 64MB cache for better read performance
    cursor.execute("PRAGMA temp_store=MEMORY")  # Temporary tables in RAM
    
    cursor.close()


def _sqlite_file(url):
    """The file path of a SQLite database URL, or None for any other database."""
    url = make_url(url)
    if url.get_backend_name() != 'sqlite' or url.database in (None, '', ':memory:'):
        return None
    return url.database


def create_app(config_name='default'):
    """Application factory pattern"""
    app = Flask(__name__)
    app.config.from_object(config[config_name])

    # Logs: stdout only (journald), in the Casetta format with the request ID. Tests keep
    # Python's default so their output stays quiet.
    if not app.testing:
        configure_logging(logging.DEBUG if app.debug else logging.INFO)
        if not app.debug:
            app.logger.info('CasettaFit startup')

    # Casetta Ops: /healthz, /metrics, request IDs, flask backup. Its database and uploads
    # are the app's own, so they always agree with the settings the app uses.
    app.config['CASETTA_DATABASE'] = _sqlite_file(app.config['SQLALCHEMY_DATABASE_URI'])
    app.config['CASETTA_UPLOAD_DIR'] = app.config['UPLOAD_FOLDER']
    CasettaOps(app, events=OPS_EVENTS)

    # Initialize extensions with app
    db.init_app(app)
    migrate.init_app(app, db, directory='app/migrations')
    login_manager.init_app(app)
    
    # Configure login
    login_manager.login_view = 'auth.login'
    login_manager.login_message = None
    login_manager.session_protection = 'strong'
    
    # Register blueprints
    from app.routes import auth, main, admin, exercises, equipment, gym, programs, calendar, workout, history, reports, goals, profile
    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(exercises.bp)
    app.register_blueprint(equipment.bp)
    app.register_blueprint(gym.bp)
    app.register_blueprint(programs.bp)
    app.register_blueprint(calendar.bp)
    app.register_blueprint(workout.bp)
    app.register_blueprint(history.bp)
    app.register_blueprint(reports.bp)
    app.register_blueprint(goals.bp)
    app.register_blueprint(profile.bp)
    
    # Register custom Jinja filters
    @app.template_filter('from_json')
    def from_json_filter(s):
        """Convert JSON string to Python object"""
        if s:
            try:
                return json.loads(s)
            except (json.JSONDecodeError, TypeError):
                return []
        return []
    
    return app
