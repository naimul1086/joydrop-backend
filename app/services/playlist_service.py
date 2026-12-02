import logging
from typing import Any

import yt_dlp

from app.services.metadata_service import (
    MediaExtractionError,
    apply_youtube_client_args,
    classify_ytdlp_error,
    get_youtube_client_strategies,
    should_retry_youtube_error,
)
from app.utils.platform_detector import detect_platform

logger = logging.getLogger(__name__)


def fetch_playlist_info(url: str, max_items: int = 100, cookies_file: str = "") -> dict[str, Any]:
    platform_info = detect_platform(url)

    if platform_info["platform"] == "spotify":
        raise MediaExtractionError(
            "Spotify playlists are DRM-protected and cannot be downloaded via JoyDrop.",
            status_code=403,
        )

    base_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": max_items,
        "socket_timeout": 25,
        "remote_components": {"ejs:github"},
    }
    if cookies_file:
        base_opts["cookiefile"] = cookies_file

    strategies: list[list[str] | None] = (
        get_youtube_client_strategies(cookies_file)
        if platform_info["platform"] == "youtube"
        else [None]
    )

    info = None
    last_download_err: yt_dlp.utils.DownloadError | None = None
    for idx, player_clients in enumerate(strategies):
        ydl_opts = apply_youtube_client_args(base_opts, player_clients)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            last_download_err = None
            break
        except yt_dlp.utils.DownloadError as exc:
            last_download_err = exc
            logger.warning(
                "yt-dlp playlist extraction failed (platform=%s, clients=%s): %s",
                platform_info["platform"],
                player_clients or "default",
                exc,
            )
            if idx + 1 < len(strategies) and should_retry_youtube_error(str(exc)):
                continue
            break
        except Exception as exc:
            logger.exception("Unexpected playlist extraction error: %s", exc)
            detail = str(exc).strip()[:180]
            if isinstance(exc, OSError) or "cookie" in detail.lower() or "netscape" in detail.lower():
                raise MediaExtractionError(
                    f"Server cookie/extractor error ({type(exc).__name__}): {detail}",
                    status_code=500,
                ) from exc
            raise MediaExtractionError(
                f"Failed to inspect playlist ({type(exc).__name__}: {detail or 'unknown error'}).",
                status_code=422,
            ) from exc

    if last_download_err is not None:
        msg, code = classify_ytdlp_error(str(last_download_err))
        raise MediaExtractionError(msg, status_code=code) from last_download_err

    if not info:
        raise MediaExtractionError("No playlist information could be retrieved.", status_code=404)

    raw_entries = info.get("entries")
    if not raw_entries:
        # Single video fallback wrapped gracefully
        single_url = info.get("webpage_url") or url
        return {
            "title": info.get("title") or "Single Media Item",
            "platform": platform_info["platform"],
            "platform_name": platform_info["platform_name"],
            "thumbnail_url": info.get("thumbnail"),
            "item_count": 1,
            "is_playlist": False,
            "items": [
                {
                    "index": 1,
                    "id": str(info.get("id") or "1"),
                    "title": info.get("title") or "Media Item",
                    "url": single_url,
                    "duration": int(info["duration"]) if isinstance(info.get("duration"), (int, float)) else None,
                    "thumbnail_url": info.get("thumbnail"),
                    "uploader": info.get("uploader") or info.get("channel"),
                }
            ],
        }

    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_entries, start=1):
        if not entry:
            continue
        item_url = entry.get("webpage_url") or entry.get("url")
        if item_url and not str(item_url).startswith("http"):
            if platform_info["platform"] == "youtube" and entry.get("id"):
                item_url = f"https://www.youtube.com/watch?v={entry['id']}"
            else:
                continue
        if not item_url:
            continue

        thumbs = entry.get("thumbnails") or []
        thumb = entry.get("thumbnail") or (thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else None)

        items.append(
            {
                "index": idx,
                "id": str(entry.get("id") or idx),
                "title": entry.get("title") or f"Track {idx}",
                "url": item_url,
                "duration": int(entry["duration"]) if isinstance(entry.get("duration"), (int, float)) else None,
                "thumbnail_url": thumb,
                "uploader": entry.get("uploader") or entry.get("channel"),
            }
        )

    if not items:
        raise MediaExtractionError("Playlist appears empty or contains only unavailable items.", status_code=404)

    playlist_thumbs = info.get("thumbnails") or []
    playlist_thumb = (
        info.get("thumbnail")
        or (playlist_thumbs[-1].get("url") if playlist_thumbs and isinstance(playlist_thumbs[-1], dict) else None)
        or items[0].get("thumbnail_url")
    )

    return {
        "title": info.get("title") or "Playlist",
        "platform": platform_info["platform"],
        "platform_name": platform_info["platform_name"],
        "thumbnail_url": playlist_thumb,
        "item_count": len(items),
        "is_playlist": True,
        "items": items,
    }
