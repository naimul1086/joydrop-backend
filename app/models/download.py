from datetime import datetime, timezone
import uuid
from app.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DownloadJob(db.Model):
    __tablename__ = "download_jobs"

    id = db.Column(db.String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    session_id = db.Column(
        db.String(64),
        db.ForeignKey("user_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    batch_id = db.Column(db.String(64), nullable=True, index=True)

    title = db.Column(db.String(512), nullable=False, default="Untitled Media")
    platform = db.Column(db.String(64), nullable=False, default="unknown")
    original_url = db.Column(db.Text, nullable=False)
    media_type = db.Column(
        db.String(16), nullable=False, default="video"
    )  # video | audio
    format = db.Column(
        db.String(16), nullable=False, default="best"
    )  # mp4, webm, best, mp3, m4a, wav
    quality = db.Column(db.String(32), nullable=False, default="best")
    thumbnail_url = db.Column(db.Text, nullable=True)

    status = db.Column(db.String(32), nullable=False, default="queued", index=True)
    # queued | processing | completed | failed | cancelled
    progress = db.Column(db.Float, nullable=False, default=0.0)
    downloaded_bytes = db.Column(db.BigInteger, nullable=True)
    total_bytes = db.Column(db.BigInteger, nullable=True)
    speed_bps = db.Column(db.Float, nullable=True)
    eta_seconds = db.Column(db.Integer, nullable=True)

    file_name = db.Column(db.String(255), nullable=True)
    file_size = db.Column(db.BigInteger, nullable=True)
    actual_resolution = db.Column(db.String(32), nullable=True)
    fps = db.Column(db.Float, nullable=True)
    audio_bitrate_kbps = db.Column(db.Integer, nullable=True)
    codec_summary = db.Column(db.String(64), nullable=True)
    artwork_embedded = db.Column(db.Boolean, nullable=True)
    artwork_note = db.Column(db.String(255), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    cancel_requested = db.Column(db.Boolean, nullable=False, default=False)
    is_deleted_from_history = db.Column(
        db.Boolean, nullable=False, default=False, index=True
    )

    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    session = db.relationship("UserSession", back_populates="downloads")

    TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

    def is_terminal(self) -> bool:
        return self.status in self.TERMINAL_STATUSES

    def to_job_dict(self) -> dict:
        return {
            "job_id": self.id,
            "batch_id": self.batch_id,
            "title": self.title,
            "platform": self.platform,
            "original_url": self.original_url,
            "media_type": self.media_type,
            "format": self.format,
            "quality": self.quality,
            "thumbnail_url": self.thumbnail_url,
            "status": self.status,
            "progress": round(float(self.progress or 0.0), 1),
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "speed_bps": self.speed_bps,
            "eta_seconds": self.eta_seconds,
            "file_name": self.file_name,
            "file_size": self.file_size,
            "actual_resolution": self.actual_resolution,
            "fps": round(self.fps, 2) if self.fps else None,
            "audio_bitrate_kbps": self.audio_bitrate_kbps,
            "codec_summary": self.codec_summary,
            "artwork_embedded": self.artwork_embedded,
            "artwork_note": self.artwork_note,
            "error_message": self.error_message,
            "download_url": (
                f"/api/v1/jobs/{self.id}/file"
                if self.status == "completed" and self.file_name
                else None
            ),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
        }

    def to_history_dict(self) -> dict:
        return {
            "download_id": self.id,
            "title": self.title,
            "platform": self.platform,
            "original_url": self.original_url,
            "media_type": self.media_type,
            "format": self.format,
            "quality": self.quality,
            "thumbnail_url": self.thumbnail_url,
            "status": self.status,
            "file_size": self.file_size,
            "actual_resolution": self.actual_resolution,
            "fps": round(self.fps, 2) if self.fps else None,
            "audio_bitrate_kbps": self.audio_bitrate_kbps,
            "codec_summary": self.codec_summary,
            "artwork_embedded": self.artwork_embedded,
            "artwork_note": self.artwork_note,
            "error_message": self.error_message,
            "download_date": (
                (self.completed_at or self.created_at).isoformat()
                if (self.completed_at or self.created_at)
                else None
            ),
        }
