from datetime import datetime, timezone
import shutil

from flask import current_app
from sqlalchemy import text

from app.api import api_response, api_v1
from app.extensions import db


@api_v1.route("/health", methods=["GET"])
def health_check():
    """GET /api/v1/health - Service health, database, and FFmpeg readiness."""
    db_ok = True
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    ffmpeg_available = shutil.which("ffmpeg") is not None
    queue_mode = "celery" if current_app.config.get("USE_CELERY") else "local-dev"

    status_code = 200 if db_ok else 503
    return api_response(
        success=db_ok,
        message="JoyDrop API is healthy" if db_ok else "Database connectivity check failed",
        data={
            "status": "ok" if db_ok else "degraded",
            "database": "connected" if db_ok else "disconnected",
            "ffmpeg_available": ffmpeg_available,
            "queue_mode": queue_mode,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        status_code=status_code,
    )
