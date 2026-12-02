import base64
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_origins(raw: str | None) -> list[str]:
    if not raw:
        return [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5500",
            "http://127.0.0.1:5500",
            "http://localhost:8080",
        ]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def _normalize_cookies_text(raw: str) -> str:
    text = (raw or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""

    if text.startswith("["):
        try:
            import json
            items = json.loads(text)
            if isinstance(items, list):
                lines = ["# Netscape HTTP Cookie File"]
                for c in items:
                    if not isinstance(c, dict) or not c.get("domain") or not c.get("name"):
                        continue
                    domain = str(c["domain"])
                    include_sub = "TRUE" if domain.startswith(".") else "FALSE"
                    path = str(c.get("path") or "/")
                    secure = "TRUE" if c.get("secure") else "FALSE"
                    expiry = str(int(float(c.get("expirationDate") or c.get("expiry") or 0)))
                    name = str(c["name"])
                    value = str(c.get("value") or "")
                    lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expiry}\t{name}\t{value}")
                if len(lines) > 1:
                    return "\n".join(lines) + "\n"
        except Exception:
            pass

    first_line = text.splitlines()[0].strip() if text.splitlines() else ""
    if not first_line.startswith("# Netscape HTTP Cookie File") and not first_line.startswith("# HTTP Cookie File"):
        text = "# Netscape HTTP Cookie File\n" + text

    return text + "\n"


def _resolve_cookies_file(base_dir: Path) -> str:
    explicit_path = os.environ.get("YTDLP_COOKIES_FILE", "").strip()
    cookies_text = ""

    if explicit_path and Path(explicit_path).is_file():
        try:
            cookies_text = _normalize_cookies_text(Path(explicit_path).read_text(encoding="utf-8-sig"))
        except Exception:
            return explicit_path

    if not cookies_text:
        raw_b64 = os.environ.get("YTDLP_COOKIES_B64", "").strip()
        if raw_b64:
            try:
                cookies_text = _normalize_cookies_text(base64.b64decode(raw_b64).decode("utf-8-sig"))
            except Exception:
                cookies_text = ""
        else:
            raw_content = os.environ.get("YTDLP_COOKIES_CONTENT", "").strip()
            if raw_content:
                cookies_text = _normalize_cookies_text(raw_content.replace("\\n", "\n"))

    if cookies_text:
        target = (base_dir / "storage" / "cookies.txt").resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(cookies_text, encoding="utf-8")
        return str(target)

    return explicit_path


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
    APP_ENV = os.environ.get("APP_ENV", os.environ.get("FLASK_ENV", "development"))
    DEBUG = False
    TESTING = False

    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "SQLALCHEMY_DATABASE_URI",
        f"sqlite:///{(BASE_DIR / 'joydrop.db').as_posix()}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    CORS_ORIGINS = _parse_origins(os.environ.get("CORS_ORIGINS"))

    TEMP_STORAGE_DIR = str((BASE_DIR / os.environ.get("TEMP_STORAGE_DIR", "storage/temp")).resolve())
    MAX_FILE_SIZE_MB = int(os.environ.get("MAX_FILE_SIZE_MB", "15360"))
    MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024 if MAX_FILE_SIZE_MB > 0 else 0
    DOWNLOAD_TIMEOUT_SECONDS = int(os.environ.get("DOWNLOAD_TIMEOUT_SECONDS", "3600"))
    TEMP_FILE_TTL_SECONDS = int(os.environ.get("TEMP_FILE_TTL_SECONDS", "7200"))
    CLEANUP_INTERVAL_SECONDS = int(os.environ.get("CLEANUP_INTERVAL_SECONDS", "300"))
    CLEANUP_ON_DELIVERY = _parse_bool(os.environ.get("CLEANUP_ON_DELIVERY"), default=True)

    # Background processing: Celery + Redis in production, separated dev runner when Redis is unavailable
    USE_CELERY = _parse_bool(os.environ.get("USE_CELERY"), default=False)
    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", REDIS_URL)
    CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

    MAX_CONCURRENT_JOBS_PER_SESSION = int(os.environ.get("MAX_CONCURRENT_JOBS_PER_SESSION", "3"))
    MAX_LOCAL_WORKERS = int(os.environ.get("MAX_LOCAL_WORKERS", "4"))
    RATE_LIMIT_REQUESTS_PER_MINUTE = int(os.environ.get("RATE_LIMIT_REQUESTS_PER_MINUTE", "60"))
    RATE_LIMIT_DOWNLOADS_PER_MINUTE = int(os.environ.get("RATE_LIMIT_DOWNLOADS_PER_MINUTE", "15"))

    # Server-only external service credentials
    SPOTIFY_CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    SPOTIFY_CLIENT_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    INSTAGRAM_SESSION_USER = os.environ.get("INSTAGRAM_SESSION_USER", "").strip()
    YTDLP_COOKIES_FILE = _resolve_cookies_file(BASE_DIR)

    # Session & request safeguards
    SESSION_HEADER_NAME = "X-Session-ID"
    MAX_BATCH_URLS = 25
    MAX_PLAYLIST_ITEMS = 100


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    DEBUG = False
    USE_CELERY = _parse_bool(os.environ.get("USE_CELERY"), default=True)


class TestingConfig(BaseConfig):
    TESTING = True
    DEBUG = False
    USE_CELERY = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    RATE_LIMIT_REQUESTS_PER_MINUTE = 1000
    RATE_LIMIT_DOWNLOADS_PER_MINUTE = 1000


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
