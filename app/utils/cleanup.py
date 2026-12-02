from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import shutil
import threading
import time

from app.utils.file_manager import ensure_temp_root, remove_job_temp_dir

logger = logging.getLogger(__name__)


def _latest_entry_mtime(entry: Path) -> float:
    latest = entry.stat().st_mtime
    try:
        for child in entry.iterdir():
            try:
                latest = max(latest, child.stat().st_mtime)
            except OSError:
                continue
    except OSError:
        pass
    return latest


def cleanup_expired_temp_dirs(
    temp_root: str,
    ttl_seconds: int,
    active_job_ids: set[str] | None = None,
) -> int:
    """Remove temporary job directories older than ttl_seconds, skipping active jobs."""
    root = ensure_temp_root(temp_root)
    cutoff = time.time() - max(ttl_seconds, 60)
    active = active_job_ids or set()
    removed = 0

    for entry in root.iterdir():
        if entry.name == ".gitkeep" or not entry.is_dir():
            continue
        if entry.name in active:
            continue
        try:
            mtime = _latest_entry_mtime(entry)
            if mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


def cleanup_abandoned_jobs(app) -> int:
    """Mark stale queued/processing jobs as failed and purge expired temp folders."""
    from app.extensions import db
    from app.models.download import DownloadJob

    cleaned_count = 0
    with app.app_context():
        ttl = app.config.get("TEMP_FILE_TTL_SECONDS", 7200)
        temp_root = app.config["TEMP_STORAGE_DIR"]

        timeout_sec = app.config.get("DOWNLOAD_TIMEOUT_SECONDS", 3600)
        stale_cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout_sec + 120)

        stale_jobs = (
            DownloadJob.query.filter(
                DownloadJob.status.in_(["queued", "processing"]),
                DownloadJob.updated_at < stale_cutoff,
            ).all()
        )
        for job in stale_jobs:
            job.status = "failed"
            job.error_message = "Job expired after exceeding processing timeout."
            remove_job_temp_dir(temp_root, job.id)
            cleaned_count += 1

        if stale_jobs:
            db.session.commit()

        active_ids = {
            row[0]
            for row in db.session.query(DownloadJob.id)
            .filter(DownloadJob.status.in_(["queued", "processing"]))
            .all()
        }
        cleaned_count += cleanup_expired_temp_dirs(temp_root, ttl, active_job_ids=active_ids)

    return cleaned_count


def start_cleanup_scheduler(app) -> threading.Thread | None:
    if app.config.get("TESTING"):
        return None

    interval = max(int(app.config.get("CLEANUP_INTERVAL_SECONDS", 300)), 30)

    def _loop():
        while True:
            time.sleep(interval)
            try:
                cleanup_abandoned_jobs(app)
            except Exception as exc:
                logger.warning("Periodic cleanup encountered an error: %s", exc)

    thread = threading.Thread(target=_loop, daemon=True, name="joydrop-temp-cleanup")
    thread.start()
    return thread