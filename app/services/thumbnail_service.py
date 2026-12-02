import logging
import subprocess
from pathlib import Path

import requests
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TIT2, TPE1

from app.utils.validators import URLValidationError, validate_safe_url

logger = logging.getLogger(__name__)


def fetch_thumbnail_bytes(thumbnail_url: str | None, timeout: int = 12) -> tuple[bytes | None, str]:
    if not thumbnail_url:
        return None, "image/jpeg"

    try:
        safe_url = validate_safe_url(thumbnail_url)
    except URLValidationError:
        return None, "image/jpeg"

    try:
        resp = requests.get(
            safe_url,
            timeout=timeout,
            headers={"User-Agent": "JoyDrop/1.0"},
            stream=True,
        )
        resp.raise_for_status()
        content_type = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
        if content_type not in {"image/jpeg", "image/jpg", "image/png", "image/webp"}:
            content_type = "image/jpeg"
        data = resp.content
        if not data or len(data) > 10 * 1024 * 1024:
            return None, content_type
        if content_type == "image/webp":
            converted = _convert_image_bytes_to_jpeg(data)
            if converted:
                return converted, "image/jpeg"
        return data, "image/jpeg" if content_type == "image/jpg" else content_type
    except Exception as exc:
        logger.info("Failed to download thumbnail artwork: %s", exc)
        return None, "image/jpeg"


def _convert_image_bytes_to_jpeg(raw_bytes: bytes) -> bytes | None:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", "pipe:0", "-f", "image2", "-vcodec", "mjpeg", "pipe:1"],
            input=raw_bytes,
            capture_output=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except Exception:
        return None
    return None


def embed_mp3_metadata(
    mp3_path: Path,
    title: str,
    artist: str | None,
    album: str | None,
    thumbnail_url: str | None,
) -> tuple[bool, str | None]:
    """Embed ID3 tags and APIC artwork into an MP3 file."""
    try:
        try:
            tags = ID3(str(mp3_path))
        except ID3NoHeaderError:
            tags = ID3()

        if title:
            tags.add(TIT2(encoding=3, text=title))
        if artist:
            tags.add(TPE1(encoding=3, text=artist))
        if album:
            tags.add(TALB(encoding=3, text=album))

        artwork_embedded = False
        artwork_note = "No thumbnail artwork available to embed."

        if thumbnail_url:
            img_bytes, mime = fetch_thumbnail_bytes(thumbnail_url)
            if img_bytes:
                tags.delall("APIC")
                tags.add(
                    APIC(
                        encoding=3,
                        mime=mime,
                        type=3,
                        desc="Cover",
                        data=img_bytes,
                    )
                )
                artwork_embedded = True
                artwork_note = "Cover artwork embedded into ID3 APIC frame."
            else:
                artwork_note = "Audio converted, but remote artwork could not be retrieved for embedding."

        tags.save(str(mp3_path), v2_version=3)
        return artwork_embedded, artwork_note
    except Exception as exc:
        logger.warning("MP3 ID3 metadata embedding failed: %s", exc)
        return False, "Audio converted, but ID3 artwork embedding failed."
