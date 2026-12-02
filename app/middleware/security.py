from collections import defaultdict, deque
from functools import wraps
import re
import threading
import time
import uuid

from flask import current_app, g, jsonify, request

from app.extensions import db
from app.models.user import UserSession, utcnow

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def is_allowed(self, key: str, max_requests: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets[key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - dq[0])))
                return False, retry_after
            dq.append(now)
            return True, 0


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def rate_limit(limit_config_key: str = "RATE_LIMIT_REQUESTS_PER_MINUTE"):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            max_req = int(current_app.config.get(limit_config_key, 60))
            client_ip = get_client_ip()
            bucket_key = f"{limit_config_key}:{client_ip}"
            allowed, retry_after = rate_limiter.is_allowed(bucket_key, max_req, window_seconds=60)
            if not allowed:
                response = jsonify(
                    {
                        "success": False,
                        "message": "Rate limit exceeded. Please wait before trying again.",
                        "data": {"retry_after_seconds": retry_after},
                    }
                )
                response.status_code = 429
                response.headers["Retry-After"] = str(retry_after)
                return response
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def resolve_or_create_session() -> UserSession:
    header_name = current_app.config.get("SESSION_HEADER_NAME", "X-Session-ID")
    incoming = (request.headers.get(header_name) or request.args.get("session_id") or "").strip()

    if incoming and SESSION_ID_RE.match(incoming):
        existing = db.session.get(UserSession, incoming)
        if existing:
            existing.last_seen_at = utcnow()
            db.session.commit()
            return existing
        created = UserSession(id=incoming)
        db.session.add(created)
        db.session.commit()
        return created

    new_session = UserSession(id=uuid.uuid4().hex)
    db.session.add(new_session)
    db.session.commit()
    return new_session


def require_session(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user_session = resolve_or_create_session()
        g.session_id = user_session.id
        g.user_session = user_session
        return fn(*args, **kwargs)

    return wrapper


def register_security_hooks(app) -> None:
    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        session_id = getattr(g, "session_id", None)
        if session_id:
            response.headers["X-Session-ID"] = session_id
        return response
