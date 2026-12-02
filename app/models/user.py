from datetime import datetime, timezone
import uuid
from app.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserSession(db.Model):
    __tablename__ = "user_sessions"

    id = db.Column(db.String(64), primary_key=True, default=lambda: uuid.uuid4().hex)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    downloads = db.relationship(
        "DownloadJob",
        back_populates="session",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def to_dict(self) -> dict:
        return {
            "session_id": self.id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
        }
