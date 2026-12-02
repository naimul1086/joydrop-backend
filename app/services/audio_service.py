from pathlib import Path
import re
from typing import Any, Callable

import yt_dlp

from app.services.thumbnail_service import embed_mp3_metadata


def _parse_bitrate(quality: str) -> str:
    if not quality or quality == "best":
        return "0"
    match = re.search(r"(\d{2,3})", quality)
    if not match:
        return "192"
    kbps = int(match.group(1))
    kbps = max(64, min(kbps, 320))
    return str(kbps)


def build_audio_ydl_options(
    output_dir: Path,
    fmt: str,
    quality: str,
    progress_hook: Callable[[dict], None],
    max_file_size_bytes: int,
    timeout_seconds: int,
    embed_thumbnail: bool = True,
    cookies_file: str = "",
    postprocessor_hook: Callable[[dict], None] | None = None,
) -> dict[str, Any]:
    codec = (fmt or "mp3").lower()
    if codec not in {"mp3", "m4a", "wav"}:
        codec = "mp3"

    preferred_quality = _parse_bitrate(quality)

    postprocessors: list[dict[str, Any]] = [
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": codec,
            "preferredquality": preferred_quality if codec != "wav" else "0",
        },
        {
            "key": "FFmpegMetadata",
            "add_metadata": True,
        },
    ]

    # For M4A, yt-dlp's EmbedThumbnail uses AtomicParsley/FFmpeg; for MP3 we also run Mutagen APIC explicitly
    if embed_thumbnail and codec == "m4a":
        postprocessors.append({"key": "EmbedThumbnail"})

    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": str(output_dir / "%(title).120B.%(ext)s"),
        "restrictfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "writethumbnail": bool(embed_thumbnail and codec == "m4a"),
        "progress_hooks": [progress_hook],
        "postprocessors": postprocessors,
        "socket_timeout": max(60, min(timeout_seconds, 120)),
        "retries": 10,
        "fragment_retries": 10,
        "file_access_retries": 5,
        "continuedl": True,
        "remote_components": {"ejs:github"},
    }

    if postprocessor_hook is not None:
        opts["postprocessor_hooks"] = [postprocessor_hook]

    if max_file_size_bytes and max_file_size_bytes > 0:
        opts["max_filesize"] = max_file_size_bytes

    if cookies_file:
        opts["cookiefile"] = cookies_file

    return opts


def execute_audio_download(
    url: str,
    ydl_opts: dict[str, Any],
    output_dir: Path,
    fmt: str,
    embed_thumbnail: bool = True,
) -> tuple[dict[str, Any], bool | None, str | None]:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True) or {}

    codec = (fmt or "mp3").lower()
    artwork_embedded: bool | None = None
    artwork_note: str | None = None

    if embed_thumbnail:
        title = info.get("title") or "Untitled Audio"
        artist = info.get("artist") or info.get("uploader") or info.get("channel")
        album = info.get("album")
        thumbnail_url = info.get("thumbnail")

        if codec == "mp3":
            mp3_files = sorted(output_dir.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
            if mp3_files:
                artwork_embedded, artwork_note = embed_mp3_metadata(
                    mp3_files[0],
                    title=title,
                    artist=artist,
                    album=album,
                    thumbnail_url=thumbnail_url,
                )
        elif codec == "m4a":
            artwork_embedded = True if thumbnail_url else False
            artwork_note = (
                "Metadata and cover artwork processed for M4A container."
                if thumbnail_url
                else "No thumbnail artwork available to embed."
            )
        elif codec == "wav":
            artwork_embedded = False
            artwork_note = "WAV format has limited artwork container support; standard metadata tags applied."

    return info, artwork_embedded, artwork_note
