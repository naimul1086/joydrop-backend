import logging
import os

from flask import Flask
from werkzeug.exceptions import HTTPException

from app.api import api_response, api_v1
from app.extensions import celery_app, cors, db, migrate
from app.middleware.security import register_security_hooks
from app.utils.cleanup import start_cleanup_scheduler
from app.utils.file_manager import ensure_temp_root
from config import CONFIG_MAP

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__)

    env_name = (
        config_name
        or os.environ.get("APP_ENV")
        or os.environ.get("FLASK_ENV")
        or "development"
    ).lower()
    config_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])
    app.config.from_object(config_cls)

    ensure_temp_root(app.config["TEMP_STORAGE_DIR"])

    db.init_app(app)
    migrate.init_app(app, db)
    cors.init_app(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=False,
        allow_headers=["Content-Type", "X-Session-ID"],
        expose_headers=["X-Session-ID", "Content-Disposition"],
        methods=["GET", "POST", "DELETE", "OPTIONS"],
    )

    celery_app.conf.update(
        broker_url=app.config["CELERY_BROKER_URL"],
        result_backend=app.config["CELERY_RESULT_BACKEND"],
    )

    # Register models so Flask-Migrate / SQLAlchemy discover metadata
    from app import models  # noqa: F401

    app.register_blueprint(api_v1)
    register_security_hooks(app)

    @app.route("/", methods=["GET"])
    def root_status():
        return api_response(
            success=True,
            message="JoyDrop API is running",
            data={"api_base": "/api/v1", "health": "/api/v1/health"},
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        return api_response(
            False, err.description or "Request error", status_code=err.code or 400
        )

    @app.errorhandler(Exception)
    def handle_unexpected_exception(err: Exception):
        app.logger.exception("Unhandled backend error: %s", err)
        return api_response(
            False, "An unexpected internal error occurred.", status_code=500
        )

    if app.config.get("TESTING"):
        with app.app_context():
            db.create_all()
    else:
        with app.app_context():
            _ensure_sqlite_spec_columns()

    start_cleanup_scheduler(app)
    return app


def _ensure_sqlite_spec_columns() -> None:
    """Safely add new optional media-spec columns on existing local SQLite databases."""
    from sqlalchemy import inspect, text

    try:
        inspector = inspect(db.engine)
        if not inspector.has_table("download_jobs"):
            return
        cols = {c["name"] for c in inspector.get_columns("download_jobs")}
        stmts = []
        if "actual_resolution" not in cols:
            stmts.append(
                "ALTER TABLE download_jobs ADD COLUMN actual_resolution VARCHAR(32)"
            )
        if "fps" not in cols:
            stmts.append("ALTER TABLE download_jobs ADD COLUMN fps FLOAT")
        if "audio_bitrate_kbps" not in cols:
            stmts.append(
                "ALTER TABLE download_jobs ADD COLUMN audio_bitrate_kbps INTEGER"
            )
        if "codec_summary" not in cols:
            stmts.append(
                "ALTER TABLE download_jobs ADD COLUMN codec_summary VARCHAR(64)"
            )
        for stmt in stmts:
            db.session.execute(text(stmt))
        if stmts:
            db.session.commit()
    except Exception:
        db.session.rollback()
