import mimetypes
import uuid

from flask import current_app, g, request, send_file
from pydantic import ValidationError

from app.api import api_response, api_v1
from app.extensions import db
from app.middleware.security import rate_limit, require_session
from app.models.download import DownloadJob
from app.tasks.download_tasks import enqueue_download_job
from app.utils.file_manager import remove_job_temp_dir, resolve_confined_job_file
from app.utils.platform_detector import detect_platform
from app.utils.validators import BatchDownloadRequest, DownloadRequest


def _active_session_job_count(session_id: str) -> int:
    return DownloadJob.query.filter(
        DownloadJob.session_id == session_id,
        DownloadJob.status.in_(["queued", "processing"]),
    ).count()


@api_v1.route("/download", methods=["POST"])
@require_session
@rate_limit("RATE_LIMIT_DOWNLOADS_PER_MINUTE")
def create_download():
    """POST /api/v1/download - Queue a single video or audio download job."""
    payload = request.get_json(silent=True) or {}
    try:
        req = DownloadRequest.model_validate(payload)
    except ValidationError as exc:
        err_msg = exc.errors()[0].get("msg", "Invalid download request.")
        return api_response(False, err_msg, status_code=400)

    platform_info = detect_platform(req.url)
    if not platform_info["supports_download"]:
        return api_response(
            False,
            platform_info.get("note") or "Downloads from this platform are not supported.",
            data={"platform": platform_info["platform"]},
            status_code=403,
        )

    max_concurrent = int(current_app.config.get("MAX_CONCURRENT_JOBS_PER_SESSION", 3))
    if _active_session_job_count(g.session_id) >= max_concurrent:
        return api_response(
            False,
            f"Concurrent job limit reached ({max_concurrent} active downloads max). Wait for a task to finish or cancel one.",
            status_code=429,
        )

    job = DownloadJob(
        session_id=g.session_id,
        title=payload.get("title") or f"{platform_info['platform_name']} Media",
        platform=platform_info["platform"],
        original_url=req.url,
        media_type=req.media_type,
        format=req.format,
        quality=req.quality,
        thumbnail_url=payload.get("thumbnail_url"),
        status="queued",
        progress=0.0,
    )
    db.session.add(job)
    db.session.commit()

    queue_backend = enqueue_download_job(job.id)

    return api_response(
        success=True,
        message="Download started",
        data={
            "job_id": job.id,
            "status": job.status,
            "queue_backend": queue_backend,
            "job": job.to_job_dict(),
        },
        status_code=202,
    )


@api_v1.route("/batch", methods=["POST"])
@require_session
@rate_limit("RATE_LIMIT_DOWNLOADS_PER_MINUTE")
def create_batch_download():
    """POST /api/v1/batch - Queue multiple download jobs (batch or selected playlist items)."""
    payload = request.get_json(silent=True) or {}
    try:
        req = BatchDownloadRequest.model_validate(payload)
    except ValidationError as exc:
        err_msg = exc.errors()[0].get("msg", "Invalid batch request.")
        return api_response(False, err_msg, status_code=400)

    max_batch = int(current_app.config.get("MAX_BATCH_URLS", 25))
    if len(req.items) > max_batch:
        return api_response(
            False,
            f"Batch size exceeds maximum limit of {max_batch} URLs per request.",
            status_code=400,
        )

    max_concurrent = int(current_app.config.get("MAX_CONCURRENT_JOBS_PER_SESSION", 3))
    active_count = _active_session_job_count(g.session_id)
    if active_count >= max_concurrent * 3:
        return api_response(
            False,
            "Too many active jobs in your session queue. Please wait for current jobs to complete.",
            status_code=429,
        )

    batch_id = uuid.uuid4().hex
    created_jobs: list[DownloadJob] = []
    skipped: list[dict] = []

    for item in req.items:
        platform_info = detect_platform(item.url)
        if not platform_info["supports_download"]:
            skipped.append(
                {
                    "url": item.url,
                    "platform": platform_info["platform"],
                    "reason": platform_info.get("note") or "Platform does not permit direct download.",
                }
            )
            continue

        media_type = item.media_type or req.media_type
        fmt = (item.format or req.format).lower()
        quality = (item.quality or req.quality).lower()

        job = DownloadJob(
            session_id=g.session_id,
            batch_id=batch_id,
            title=f"{platform_info['platform_name']} Media",
            platform=platform_info["platform"],
            original_url=item.url,
            media_type=media_type,
            format=fmt,
            quality=quality,
            status="queued",
            progress=0.0,
        )
        db.session.add(job)
        created_jobs.append(job)

    if not created_jobs:
        return api_response(
            False,
            "No downloadable URLs were found in the batch.",
            data={"skipped": skipped},
            status_code=400,
        )

    db.session.commit()

    for job in created_jobs:
        enqueue_download_job(job.id)

    return api_response(
        success=True,
        message=f"Queued {len(created_jobs)} download job(s)",
        data={
            "batch_id": batch_id,
            "jobs": [job.to_job_dict() for job in created_jobs],
            "skipped": skipped,
        },
        status_code=202,
    )


@api_v1.route("/jobs/<string:job_id>", methods=["GET"])
@require_session
def get_job_status(job_id: str):
    """GET /api/v1/jobs/{job_id} - Retrieve live progress and status for a session-owned job."""
    job = DownloadJob.query.filter_by(id=job_id, session_id=g.session_id).first()
    if not job:
        return api_response(False, "Download job not found.", status_code=404)

    return api_response(
        success=True,
        message="Job status retrieved",
        data=job.to_job_dict(),
    )


@api_v1.route("/jobs/<string:job_id>/cancel", methods=["POST"])
@require_session
def cancel_job(job_id: str):
    """POST /api/v1/jobs/{job_id}/cancel - Cancel an active or queued download job."""
    job = DownloadJob.query.filter_by(id=job_id, session_id=g.session_id).first()
    if not job:
        return api_response(False, "Download job not found.", status_code=404)

    if job.status in {"completed", "failed", "cancelled"}:
        return api_response(
            False,
            f"Cannot cancel a job that is already {job.status}.",
            data=job.to_job_dict(),
            status_code=409,
        )

    job.cancel_requested = True
    job.status = "cancelled"
    job.error_message = "Cancelled by user."
    db.session.commit()
    remove_job_temp_dir(current_app.config["TEMP_STORAGE_DIR"], job.id)

    return api_response(
        success=True,
        message="Download job cancelled",
        data=job.to_job_dict(),
    )


@api_v1.route("/jobs/<string:job_id>/file", methods=["GET"])
@require_session
def download_job_file(job_id: str):
    """GET /api/v1/jobs/{job_id}/file - Deliver temporary media file and clean up after delivery."""
    job = DownloadJob.query.filter_by(id=job_id, session_id=g.session_id).first()
    if not job:
        return api_response(False, "Download job not found.", status_code=404)

    if job.status != "completed" or not job.file_name:
        return api_response(False, "File is not ready for download.", status_code=409)

    temp_root = current_app.config["TEMP_STORAGE_DIR"]
    try:
        file_path = resolve_confined_job_file(temp_root, job.id, job.file_name)
    except ValueError:
        return api_response(False, "Invalid file reference.", status_code=400)

    if not file_path.exists() or not file_path.is_file():
        return api_response(
            False,
            "Temporary media file has expired and was cleaned up. Please retry the download.",
            status_code=410,
        )

    mime_type, _ = mimetypes.guess_type(str(file_path))
    response = send_file(
        file_path,
        mimetype=mime_type or "application/octet-stream",
        as_attachment=True,
        download_name=job.file_name,
        conditional=False,
    )

    if current_app.config.get("CLEANUP_ON_DELIVERY", True):
        response.call_on_close(lambda: remove_job_temp_dir(temp_root, job.id))

    return response
