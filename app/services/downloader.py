import json
import logging
from pathlib import Path
import re
import shutil
import subprocess
import time

import yt_dlp

from app.extensions import db
from app.models.download import DownloadJob, utcnow
from app.services.audio_service import build_audio_ydl_options, execute_audio_download
from app.services.metadata_service import (
    apply_youtube_client_args,
    classify_ytdlp_error,
    get_youtube_client_strategies,
    should_retry_youtube_error,
)
from app.services.video_service import build_video_ydl_options, execute_video_download
from app.utils.file_manager import (
    get_job_temp_dir,
    remove_job_temp_dir,
    sanitize_filename,
    validate_file_size,
)

logger = logging.getLogger(__name__)

AUDIO_ONLY_EXTENSIONS = {".m4a", ".mp3", ".aac", ".opus", ".ogg", ".wav", ".flac", ".wma"}
UNMERGED_STREAM_RE = re.compile(r"\.f\d{2,4}\.", re.IGNORECASE)


class DownloadCancelledError(Exception):
    """Raised internally when a user cancels an active download job."""


def _parse_fps_rate(rate_str: str | None) -> float | None:
    if not rate_str or rate_str in {"0/0", "0"}:
        return None
    try:
        if "/" in str(rate_str):
            num, den = str(rate_str).split("/", 1)
            den_f = float(den)
            if den_f <= 0:
                return None
            val = float(num) / den_f
        else:
            val = float(rate_str)
        return round(val, 2) if 0 < val <= 240 else None
    except (ValueError, ZeroDivisionError):
        return None


def _extract_downloaded_specs(file_path: Path, info: dict, media_type: str) -> dict:
    actual_resolution = None
    fps = None
    audio_bitrate_kbps = None
    vcodec = None
    acodec = None
    ffprobe_checked = False
    ffprobe_has_video = False

    # 1. Ground-truth inspection via FFprobe when available
    if shutil.which("ffprobe") and file_path.exists():
        try:
            proc = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_streams",
                    "-show_format",
                    str(file_path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                probe = json.loads(proc.stdout)
                streams = probe.get("streams") or []
                if streams:
                    ffprobe_checked = True
                for stream in streams:
                    ctype = stream.get("codec_type")
                    if ctype == "video":
                        codec_lower = (stream.get("codec_name") or "").lower()
                        # Ignore embedded cover-art MJPEG/PNG thumbnails as video streams
                        disposition = stream.get("disposition") or {}
                        if disposition.get("attached_pic") or codec_lower in {"mjpeg", "png", "webp"}:
                            continue
                        ffprobe_has_video = True
                        if not actual_resolution:
                            h = stream.get("height")
                            w = stream.get("width")
                            if h:
                                actual_resolution = f"{h}p"
                            elif w and h:
                                actual_resolution = f"{w}x{h}"
                            fps = _parse_fps_rate(stream.get("avg_frame_rate")) or _parse_fps_rate(stream.get("r_frame_rate"))
                            vcodec = (stream.get("codec_name") or "").upper() or None
                    elif ctype == "audio" and not acodec:
                        acodec = (stream.get("codec_name") or "").upper() or None
                        br = stream.get("bit_rate")
                        if br and str(br).isdigit():
                            audio_bitrate_kbps = max(1, int(round(int(br) / 1000)))
                if not audio_bitrate_kbps:
                    fmt_br = (probe.get("format") or {}).get("bit_rate")
                    if media_type == "audio" and fmt_br and str(fmt_br).isdigit():
                        audio_bitrate_kbps = max(1, int(round(int(fmt_br) / 1000)))
        except Exception as exc:
            logger.debug("ffprobe inspection skipped: %s", exc)

    # 2. Fallback / enrichment from yt-dlp info dictionary
    req_formats = info.get("requested_formats") or []
    for rf in req_formats:
        if rf.get("vcodec") and rf.get("vcodec") != "none":
            if not actual_resolution and rf.get("height"):
                actual_resolution = f"{rf['height']}p"
            if not fps and rf.get("fps"):
                fps = round(float(rf["fps"]), 2)
            if not vcodec:
                vcodec = str(rf["vcodec"]).split(".")[0].upper()
        if rf.get("acodec") and rf.get("acodec") != "none":
            if not acodec:
                acodec = str(rf["acodec"]).split(".")[0].upper()
            if not audio_bitrate_kbps and rf.get("abr"):
                audio_bitrate_kbps = int(round(float(rf["abr"])))

    if not actual_resolution and info.get("height") and media_type == "video":
        actual_resolution = f"{info['height']}p"
    if not fps and info.get("fps") and media_type == "video":
        fps = round(float(info["fps"]), 2)
    if not audio_bitrate_kbps and info.get("abr"):
        audio_bitrate_kbps = int(round(float(info["abr"])))
    if not vcodec and info.get("vcodec") and info.get("vcodec") != "none" and media_type == "video":
        vcodec = str(info["vcodec"]).split(".")[0].upper()
    if not acodec and info.get("acodec") and info.get("acodec") != "none":
        acodec = str(info["acodec"]).split(".")[0].upper()

    codec_parts = [c for c in (vcodec, acodec) if c]
    codec_summary = " / ".join(codec_parts) if codec_parts else None
    has_video_stream = ffprobe_has_video if ffprobe_checked else bool(vcodec or actual_resolution)

    return {
        "actual_resolution": actual_resolution,
        "fps": fps,
        "audio_bitrate_kbps": audio_bitrate_kbps,
        "codec_summary": codec_summary,
        "ffprobe_checked": ffprobe_checked,
        "ffprobe_has_video": ffprobe_has_video,
        "has_video_stream": has_video_stream,
    }


def _find_output_file(job_dir: Path, preferred_ext: str | None = None, media_type: str = "video") -> Path:
    candidates = [
        p
        for p in job_dir.iterdir()
        if p.is_file() and not p.name.endswith((".part", ".ytdl", ".tmp", ".webp", ".jpg", ".png"))
    ]
    if not candidates:
        part_files = [p for p in job_dir.iterdir() if p.is_file() and p.name.endswith(".part")]
        if part_files:
            raise ValueError(
                "Video stream download was interrupted before completion. Please retry."
            )
        raise FileNotFoundError("Media conversion completed, but no output file was produced.")

    if media_type == "video":
        non_audio_candidates = [p for p in candidates if p.suffix.lower() not in AUDIO_ONLY_EXTENSIONS]
        if not non_audio_candidates:
            raise ValueError(
                "Video stream failed to download or merge (only an audio file was produced). "
                "Check MAX_FILE_SIZE_MB in backend/.env or retry."
            )
        merged_candidates = [p for p in non_audio_candidates if not UNMERGED_STREAM_RE.search(p.name)]
        pool = merged_candidates or non_audio_candidates
    else:
        pool = candidates

    if preferred_ext and preferred_ext != "best":
        matching = [p for p in pool if p.suffix.lower() == f".{preferred_ext.lower()}"]
        if matching:
            return max(matching, key=lambda p: p.stat().st_mtime)
    return max(pool, key=lambda p: p.stat().st_mtime)


def run_download_job(app, job_id: str) -> None:
    with app.app_context():
        job = db.session.get(DownloadJob, job_id)
        if not job:
            return

        if job.cancel_requested or job.status == "cancelled":
            job.status = "cancelled"
            db.session.commit()
            remove_job_temp_dir(app.config["TEMP_STORAGE_DIR"], job_id)
            return

        if job.platform == "spotify":
            job.status = "failed"
            job.error_message = (
                "Spotify streams are DRM-protected and cannot be downloaded. "
                "Use Inspect to view authorized metadata and official links."
            )
            db.session.commit()
            return

        job.status = "processing"
        job.progress = 0.0
        job.error_message = None
        db.session.commit()

        temp_root = app.config["TEMP_STORAGE_DIR"]
        max_bytes = int(app.config.get("MAX_FILE_SIZE_BYTES", 15360 * 1024 * 1024))
        timeout_sec = int(app.config.get("DOWNLOAD_TIMEOUT_SECONDS", 3600))
        cookies_file = app.config.get("YTDLP_COOKIES_FILE", "")
        job_dir = get_job_temp_dir(temp_root, job_id)

        last_flush = [0.0]

        def progress_hook(data: dict) -> None:
            now = time.monotonic()
            current_job = db.session.get(DownloadJob, job_id)
            if not current_job or current_job.cancel_requested or current_job.status == "cancelled":
                raise DownloadCancelledError("Download cancelled by user.")

            status = data.get("status")
            if status == "downloading":
                downloaded = data.get("downloaded_bytes") or 0
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                speed = data.get("speed")
                eta = data.get("eta")

                if max_bytes > 0 and (downloaded > max_bytes or (total and total > max_bytes)):
                    limit_mb = max_bytes // (1024 * 1024)
                    raise ValueError(
                        f"Media exceeds the server file size limit ({limit_mb} MB). "
                        "Increase MAX_FILE_SIZE_MB in backend/.env (or set 0 for unlimited)."
                    )

                pct = 0.0
                if total and total > 0:
                    pct = min(98.0, round((downloaded / total) * 100.0, 1))

                if now - last_flush[0] >= 0.6:
                    current_job.progress = pct
                    current_job.downloaded_bytes = int(downloaded)
                    current_job.total_bytes = int(total) if total else None
                    current_job.speed_bps = float(speed) if speed else None
                    current_job.eta_seconds = int(eta) if eta is not None else None
                    current_job.updated_at = utcnow()
                    db.session.commit()
                    last_flush[0] = now
            elif status == "finished":
                current_job.progress = 99.0
                current_job.eta_seconds = 0
                current_job.updated_at = utcnow()
                db.session.commit()

        def postprocessor_hook(data: dict) -> None:
            current_job = db.session.get(DownloadJob, job_id)
            if not current_job or current_job.cancel_requested or current_job.status == "cancelled":
                raise DownloadCancelledError("Download cancelled by user.")
            current_job.progress = 99.0
            current_job.updated_at = utcnow()
            db.session.commit()

        try:
            artwork_embedded = None
            artwork_note = None

            strategies: list[list[str] | None] = (
                get_youtube_client_strategies(cookies_file)
                if job.platform == "youtube"
                else [None]
            )

            if job.media_type == "audio":
                base_opts = build_audio_ydl_options(
                    output_dir=job_dir,
                    fmt=job.format,
                    quality=job.quality,
                    progress_hook=progress_hook,
                    max_file_size_bytes=max_bytes,
                    timeout_seconds=timeout_sec,
                    embed_thumbnail=True,
                    cookies_file=cookies_file,
                    postprocessor_hook=postprocessor_hook,
                )
            else:
                base_opts = build_video_ydl_options(
                    output_dir=job_dir,
                    fmt=job.format,
                    quality=job.quality,
                    progress_hook=progress_hook,
                    max_file_size_bytes=max_bytes,
                    timeout_seconds=timeout_sec,
                    cookies_file=cookies_file,
                    postprocessor_hook=postprocessor_hook,
                )

            info = {}
            for idx, player_clients in enumerate(strategies):
                attempt_opts = (
                    base_opts
                    if player_clients is None
                    else apply_youtube_client_args(base_opts, player_clients)
                )
                try:
                    if job.media_type == "audio":
                        info, artwork_embedded, artwork_note = execute_audio_download(
                            job.original_url,
                            attempt_opts,
                            output_dir=job_dir,
                            fmt=job.format,
                            embed_thumbnail=True,
                        )
                    else:
                        info = execute_video_download(job.original_url, attempt_opts)
                    break
                except yt_dlp.utils.DownloadError as exc:
                    logger.warning(
                        "Job %s yt-dlp download failed (platform=%s, clients=%s): %s",
                        job_id,
                        job.platform,
                        player_clients or "default",
                        exc,
                    )
                    if idx + 1 < len(strategies) and should_retry_youtube_error(str(exc)):
                        continue
                    raise

            # Check cancellation once more before finalizing
            job = db.session.get(DownloadJob, job_id)
            if not job or job.cancel_requested or job.status == "cancelled":
                raise DownloadCancelledError("Download cancelled by user.")

            output_file = _find_output_file(job_dir, preferred_ext=job.format, media_type=job.media_type)
            file_size = validate_file_size(output_file, max_bytes)

            safe_name = sanitize_filename(output_file.name)
            if safe_name != output_file.name:
                target_path = job_dir / safe_name
                output_file.rename(target_path)
                output_file = target_path

            specs = _extract_downloaded_specs(output_file, info, job.media_type)

            if job.media_type == "video" and not specs["has_video_stream"]:
                raise ValueError(
                    "Downloaded output contains audio only without a video stream. "
                    "Please try 'Best available' or 'WebM' format, or ensure FFmpeg is installed."
                )

            job.title = info.get("title") or job.title
            job.thumbnail_url = info.get("thumbnail") or job.thumbnail_url
            job.file_name = output_file.name
            job.file_size = file_size
            job.actual_resolution = specs["actual_resolution"]
            job.fps = specs["fps"]
            job.audio_bitrate_kbps = specs["audio_bitrate_kbps"]
            job.codec_summary = specs["codec_summary"]
            job.total_bytes = file_size
            job.downloaded_bytes = file_size
            job.progress = 100.0
            job.speed_bps = None
            job.eta_seconds = 0
            job.artwork_embedded = artwork_embedded
            job.artwork_note = artwork_note
            job.status = "completed"
            job.completed_at = utcnow()
            db.session.commit()

        except DownloadCancelledError:
            job = db.session.get(DownloadJob, job_id)
            if job:
                job.status = "cancelled"
                job.error_message = "Cancelled by user."
                db.session.commit()
            remove_job_temp_dir(temp_root, job_id)

        except yt_dlp.utils.DownloadError as exc:
            msg, _ = classify_ytdlp_error(str(exc))
            job = db.session.get(DownloadJob, job_id)
            if job:
                job.status = "failed"
                job.error_message = msg
                db.session.commit()
            remove_job_temp_dir(temp_root, job_id)

        except Exception as exc:
            logger.exception("Job %s failed: %s", job_id, exc)
            job = db.session.get(DownloadJob, job_id)
            if job:
                job.status = "failed"
                job.error_message = str(exc) if isinstance(exc, (ValueError, FileNotFoundError)) else "Media processing failed."
                db.session.commit()
            remove_job_temp_dir(temp_root, job_id)
