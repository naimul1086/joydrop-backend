from pathlib import Path
import re
from typing import Any, Callable

import yt_dlp


def _parse_height(quality: str) -> int | None:
    if not quality or quality == "best":
        return None
    match = re.search(r"(\d{3,4})", quality)
    return int(match.group(1)) if match else None


def build_video_ydl_options(
    output_dir: Path,
    fmt: str,
    quality: str,
    progress_hook: Callable[[dict], None],
    max_file_size_bytes: int,
    timeout_seconds: int,
    cookies_file: str = "",
    postprocessor_hook: Callable[[dict], None] | None = None,
) -> dict[str, Any]:
    height = _parse_height(quality)
    fmt = (fmt or "best").lower()

    if height:
        if fmt == "mp4":
            format_spec = (
                f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                f"bestvideo[height<={height}]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}][ext=mp4][vcodec!=none][acodec!=none]/"
                f"best[height<={height}][vcodec!=none][acodec!=none]/"
                f"best[vcodec!=none][acodec!=none]/"
                f"bv*[height<={height}]+ba/"
                f"best[height<={height}][vcodec!=none]/best[vcodec!=none]"
            )
        elif fmt == "webm":
            format_spec = (
                f"bestvideo[height<={height}][ext=webm]+bestaudio[ext=webm]/"
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}][ext=webm][vcodec!=none][acodec!=none]/"
                f"best[height<={height}][vcodec!=none][acodec!=none]/"
                f"best[vcodec!=none][acodec!=none]/"
                f"bv*[height<={height}]+ba/"
                f"best[height<={height}][vcodec!=none]/best[vcodec!=none]"
            )
        else:
            format_spec = (
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}][vcodec!=none][acodec!=none]/"
                f"best[vcodec!=none][acodec!=none]/"
                f"bv*[height<={height}]+ba/"
                f"best[height<={height}][vcodec!=none]/best[vcodec!=none]"
            )
    else:
        if fmt == "mp4":
            format_spec = (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo[vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                "bestvideo+bestaudio[ext=m4a]/"
                "bestvideo+bestaudio/"
                "best[ext=mp4][vcodec!=none][acodec!=none]/"
                "best[vcodec!=none][acodec!=none]/"
                "bv*+ba/"
                "best[ext=mp4][vcodec!=none]/best[vcodec!=none]"
            )
        elif fmt == "webm":
            format_spec = (
                "bestvideo[ext=webm]+bestaudio[ext=webm]/"
                "bestvideo+bestaudio/"
                "best[ext=webm][vcodec!=none][acodec!=none]/"
                "best[vcodec!=none][acodec!=none]/"
                "bv*+ba/"
                "best[ext=webm][vcodec!=none]/best[vcodec!=none]"
            )
        else:
            format_spec = (
                "bestvideo+bestaudio/"
                "best[vcodec!=none][acodec!=none]/"
                "bv*+ba/"
                "best[vcodec!=none]"
            )

    opts: dict[str, Any] = {
        "format": format_spec,
        "outtmpl": str(output_dir / "%(title).120B.%(ext)s"),
        "restrictfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [progress_hook],
        # Enforce max_file_size_bytes explicitly in progress_hook & validate_file_size
        # rather than passing yt-dlp's max_filesize (which silently skips video streams
        # and leaves an audio-only file behind).
        "socket_timeout": max(60, min(timeout_seconds, 120)),
        "retries": 10,
        "fragment_retries": 10,
        "file_access_retries": 5,
        "concurrent_fragment_downloads": 4,
        "continuedl": True,
        "remote_components": {"ejs:github"},
    }

    if postprocessor_hook is not None:
        opts["postprocessor_hooks"] = [postprocessor_hook]

    if fmt in {"mp4", "webm"}:
        # Remux container fast without triggering slow CPU re-encoding on 4K 60fps files
        opts["merge_output_format"] = fmt

    if cookies_file:
        opts["cookiefile"] = cookies_file

    return opts


def execute_video_download(url: str, ydl_opts: dict[str, Any]) -> dict[str, Any]:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
    return info or {}
