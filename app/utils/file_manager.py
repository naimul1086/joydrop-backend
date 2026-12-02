import os
import re
import shutil
from pathlib import Path

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")


def ensure_temp_root(temp_root: str) -> Path:
    root = Path(temp_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def sanitize_filename(name: str, default_name: str = "media_download") -> str:
    base = (name or "").strip().replace("\x00", "")
    base = os.path.basename(base)
    base = SAFE_FILENAME_RE.sub("_", base).strip(" ._")
    if not base:
        base = default_name
    if len(base) > 180:
        stem, ext = os.path.splitext(base)
        base = f"{stem[:180 - len(ext)]}{ext}"
    return base


def get_job_temp_dir(temp_root: str, job_id: str) -> Path:
    safe_job_id = re.sub(r"[^A-Za-z0-9_-]", "", job_id)
    if not safe_job_id:
        raise ValueError("Invalid job identifier.")
    root = ensure_temp_root(temp_root)
    job_dir = (root / safe_job_id).resolve()
    if not str(job_dir).startswith(str(root) + os.sep):
        raise ValueError("Resolved job directory escapes temporary storage root.")
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def resolve_confined_job_file(temp_root: str, job_id: str, file_name: str) -> Path:
    job_dir = get_job_temp_dir(temp_root, job_id)
    safe_name = os.path.basename(file_name or "")
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("Invalid file name.")
    candidate = (job_dir / safe_name).resolve()
    if not str(candidate).startswith(str(job_dir) + os.sep):
        raise ValueError("File path escapes job temporary directory.")
    return candidate


def remove_job_temp_dir(temp_root: str, job_id: str) -> bool:
    safe_job_id = re.sub(r"[^A-Za-z0-9_-]", "", job_id or "")
    if not safe_job_id:
        return False
    root = ensure_temp_root(temp_root)
    job_dir = (root / safe_job_id).resolve()
    if not str(job_dir).startswith(str(root) + os.sep):
        return False
    if job_dir.exists() and job_dir.is_dir():
        shutil.rmtree(job_dir, ignore_errors=True)
        return True
    return False


def validate_file_size(file_path: Path, max_size_bytes: int) -> int:
    if not file_path.exists() or not file_path.is_file():
        raise FileNotFoundError("Output file could not be located.")
    size = file_path.stat().st_size
    if size <= 0:
        raise ValueError("Output file is empty.")
    if max_size_bytes > 0 and size > max_size_bytes:
        raise ValueError("Downloaded media exceeds the server file size limit.")
    return size