from concurrent.futures import ThreadPoolExecutor
import logging
import threading

from flask import current_app

from app.extensions import celery_app
from app.services.downloader import run_download_job

logger = logging.getLogger(__name__)

_DEV_EXECUTOR_LOCK = threading.Lock()
_DEV_EXECUTOR: ThreadPoolExecutor | None = None


def _get_dev_executor(max_workers: int) -> ThreadPoolExecutor:
    global _DEV_EXECUTOR
    with _DEV_EXECUTOR_LOCK:
        if _DEV_EXECUTOR is None:
            _DEV_EXECUTOR = ThreadPoolExecutor(
                max_workers=max(1, max_workers),
                thread_name_prefix="joydrop-dev-worker",
            )
        return _DEV_EXECUTOR


@celery_app.task(name="joydrop.process_download", bind=True)
def process_download_task(self, job_id: str) -> None:
    """Celery production task for processing a single media download job."""
    from app import create_app

    app = create_app()
    run_download_job(app, job_id)


def enqueue_download_job(job_id: str) -> str:
    """
    Dispatch a download job to Celery + Redis when USE_CELERY is enabled,
    or to the separated local-development ThreadPool runner when Redis is unavailable.
    """
    app = current_app._get_current_object()

    if app.config.get("TESTING"):
        return "testing-deferred"

    if app.config.get("USE_CELERY"):
        celery_app.conf.update(
            broker_url=app.config["CELERY_BROKER_URL"],
            result_backend=app.config["CELERY_RESULT_BACKEND"],
        )
        process_download_task.delay(job_id)
        return "celery"

    workers = int(app.config.get("MAX_LOCAL_WORKERS", 4))
    executor = _get_dev_executor(workers)
    executor.submit(run_download_job, app, job_id)
    return "local-dev-runner"
