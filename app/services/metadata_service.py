import logging
from typing import Any

import yt_dlp

from app.services.instagram_service import fetch_instagram_metadata
from app.services.spotify_service import fetch_spotify_metadata
from app.utils.platform_detector import detect_platform

logger = logging.getLogger(__name__)


class MediaExtractionError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def classify_ytdlp_error(raw_error: str) -> tuple[str, int]:
    lower = (raw_error or "").lower()
    if "not a bot" in lower or "confirm you're not a bot" in lower or "confirm you\u2019re not a bot" in lower:
        return (
            "YouTube blocked the server IP with a bot verification check. "
            "Add YouTube cookies on the backend (YTDLP_COOKIES_FILE or YTDLP_COOKIES_B64) or run locally.",
            403,
        )
    if "private" in lower or "login" in lower or "sign in" in lower or "cookies" in lower or "authentication" in lower:
        return "This media is private or requires authentication and cannot be downloaded.", 403
    if "429" in lower or "rate limit" in lower or "too many requests" in lower:
        return "The source platform is currently rate-limiting requests. Please try again later.", 429
    if "drm" in lower or "protected" in lower or "widevine" in lower:
        return "This media is DRM-protected and cannot be downloaded.", 403
    if "unsupported url" in lower:
        return "This URL is not supported by the media extractor.", 400
    if "unavailable" in lower or "404" in lower or "removed" in lower or "expired" in lower or "not found" in lower:
        return "This media is unavailable, removed, or the link has expired.", 404
    if "geo" in lower or "country" in lower:
        return "This media is geo-restricted in the server region.", 403
    if "javascript" in lower or "js runtime" in lower or "ejs" in lower:
        return "YouTube challenge solver failed on the server. Ensure Deno and yt-dlp[default] are installed.", 500
    if "requested format is not available" in lower or "no video formats" in lower:
        return "No compatible media streams were returned for this URL.", 422
    return "Unable to inspect or extract media from this URL.", 422


def get_youtube_client_strategies(cookies_file: str = "") -> list[list[str] | None]:
    if cookies_file:
        return [None, ["tv", "web"], ["mweb", "web"]]
    return [None, ["android_vr", "tv"], ["ios", "android"], ["tv_embedded", "web_embedded"]]


def apply_youtube_client_args(opts: dict[str, Any], player_clients: list[str] | None) -> dict[str, Any]:
    updated = dict(opts)
    updated.setdefault("remote_components", {"ejs:github"})
    if player_clients:
        extractor_args = dict(updated.get("extractor_args") or {})
        yt_args = dict(extractor_args.get("youtube") or {})
        yt_args["player_client"] = player_clients
        extractor_args["youtube"] = yt_args
        updated["extractor_args"] = extractor_args
    return updated


def should_retry_youtube_error(raw_error: str) -> bool:
    lower = (raw_error or "").lower()
    permanent_markers = ("unsupported url", "drm", "widevine", "private video", "video unavailable")
    if any(marker in lower for marker in permanent_markers):
        return False
    return True


def _build_base_ydl_opts(cookies_file: str = "", player_clients: list[str] | None = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "socket_timeout": 20,
        "remote_components": {"ejs:github"},
    }
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return apply_youtube_client_args(opts, player_clients)


def _extract_available_options(info: dict[str, Any]) -> dict[str, Any]:
    formats = info.get("formats") or []

    heights: set[int] = set()
    fps_by_height: dict[int, int] = {}
    all_fps: set[int] = set()
    video_exts: set[str] = set()
    audio_abrs: set[int] = set()
    has_video = False
    has_audio = False

    for fmt in formats:
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        ext = (fmt.get("ext") or "").lower()
        height = fmt.get("height")
        fps_val = fmt.get("fps")
        abr = fmt.get("abr")

        if vcodec and vcodec != "none":
            has_video = True
            rounded_fps = int(round(float(fps_val))) if isinstance(fps_val, (int, float)) and fps_val > 0 else None
            if rounded_fps:
                all_fps.add(rounded_fps)
            if isinstance(height, int) and height >= 144:
                heights.add(height)
                if rounded_fps:
                    fps_by_height[height] = max(fps_by_height.get(height, 0), rounded_fps)
            if ext in {"mp4", "webm"}:
                video_exts.add(ext)

        if acodec and acodec != "none":
            has_audio = True
            if isinstance(abr, (int, float)) and abr > 0:
                audio_abrs.add(int(round(abr)))

    standard_heights = [360, 480, 720, 1080, 1440, 2160]
    available_heights = sorted({h for h in heights if h in standard_heights or h >= 360})

    max_fps = max(all_fps) if all_fps else None
    video_qualities = [
        {
            "value": "best",
            "label": f"Best available ({max_fps} fps)" if max_fps and max_fps > 30 else "Best available",
        }
    ]
    for h in available_heights:
        base_label = "4K (2160p)" if h == 2160 else ("2K (1440p)" if h == 1440 else f"{h}p")
        h_fps = fps_by_height.get(h)
        label = f"{base_label} · {h_fps} fps" if h_fps else base_label
        video_qualities.append({"value": f"{h}p", "label": label})

    video_formats = []
    if has_video or formats:
        video_formats.append({"value": "best", "label": "Best available"})
        if "mp4" in video_exts or not video_exts:
            video_formats.append({"value": "mp4", "label": "MP4"})
        if "webm" in video_exts or has_video:
            video_formats.append({"value": "webm", "label": "WebM"})

    audio_qualities = [{"value": "best", "label": "Best available"}]
    max_abr = max(audio_abrs) if audio_abrs else 320
    for kbps in (128, 192, 256, 320):
        # Offer standard target bitrates supported via FFmpeg up to reasonable ceiling
        if kbps <= max(max_abr, 192) or kbps in (128, 192):
            audio_qualities.append({"value": f"{kbps}", "label": f"{kbps} kbps"})
    if max_abr >= 256 and {"value": "320", "label": "320 kbps"} not in audio_qualities:
        audio_qualities.append({"value": "320", "label": "320 kbps"})

    audio_formats = []
    if has_audio or has_video or formats:
        audio_formats = [
            {"value": "mp3", "label": "MP3"},
            {"value": "m4a", "label": "M4A"},
            {"value": "wav", "label": "WAV"},
        ]

    return {
        "has_video": has_video,
        "has_audio": has_audio,
        "video_formats": video_formats,
        "video_qualities": video_qualities,
        "audio_formats": audio_formats,
        "audio_qualities": audio_qualities,
        "max_height": max(heights) if heights else None,
        "max_fps": max_fps,
        "max_audio_kbps": max(audio_abrs) if audio_abrs else None,
    }


def fetch_media_info(url: str, config: dict | None = None) -> dict[str, Any]:
    config = config or {}
    platform_info = detect_platform(url)

    if platform_info["platform"] == "spotify":
        return fetch_spotify_metadata(
            url,
            client_id=config.get("SPOTIFY_CLIENT_ID", ""),
            client_secret=config.get("SPOTIFY_CLIENT_SECRET", ""),
        )

    insta_meta = None
    if platform_info["platform"] == "instagram":
        insta_meta = fetch_instagram_metadata(
            url,
            session_user=config.get("INSTAGRAM_SESSION_USER", ""),
        )

    cookies_file = config.get("YTDLP_COOKIES_FILE", "")
    strategies: list[list[str] | None] = (
        get_youtube_client_strategies(cookies_file)
        if platform_info["platform"] == "youtube"
        else [None]
    )

    info = None
    last_download_err: yt_dlp.utils.DownloadError | None = None

    for idx, player_clients in enumerate(strategies):
        ydl_opts = _build_base_ydl_opts(cookies_file=cookies_file, player_clients=player_clients)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            last_download_err = None
            break
        except yt_dlp.utils.DownloadError as exc:
            last_download_err = exc
            logger.warning(
                "yt-dlp info extraction failed (platform=%s, clients=%s): %s",
                platform_info["platform"],
                player_clients or "default",
                exc,
            )
            if idx + 1 < len(strategies) and should_retry_youtube_error(str(exc)):
                continue
            break
        except Exception as exc:
            logger.exception("Unexpected metadata extraction error: %s", exc)
            detail = str(exc).strip()[:180]
            if isinstance(exc, OSError) or "cookie" in detail.lower() or "netscape" in detail.lower():
                raise MediaExtractionError(
                    f"Server cookie/extractor error ({type(exc).__name__}): {detail}",
                    status_code=500,
                ) from exc
            raise MediaExtractionError(
                f"Could not inspect media ({type(exc).__name__}: {detail or 'unknown error'}).",
                status_code=422,
            ) from exc

    if last_download_err is not None:
        msg, code = classify_ytdlp_error(str(last_download_err))
        raise MediaExtractionError(msg, status_code=code) from last_download_err

    if not info:
        raise MediaExtractionError("No media information was returned for this URL.", status_code=404)

    if "entries" in info and isinstance(info["entries"], list) and info.get("_type") == "playlist":
        # If caller sent a playlist URL to /info, report first item preview and playlist flag
        entries = [e for e in info["entries"] if e]
        first = entries[0] if entries else {}
        return {
            "title": info.get("title") or first.get("title") or "Media Playlist",
            "uploader": info.get("uploader") or info.get("channel") or first.get("uploader"),
            "album": None,
            "platform": platform_info["platform"],
            "platform_name": platform_info["platform_name"],
            "thumbnail_url": info.get("thumbnail") or first.get("thumbnail"),
            "duration": first.get("duration"),
            "is_playlist": True,
            "playlist_count": len(entries),
            "supports_download": True,
            "drm_protected": False,
            "filesize_approx": None,
            "video_formats": [
                {"value": "best", "label": "Best available"},
                {"value": "mp4", "label": "MP4"},
                {"value": "webm", "label": "WebM"},
            ],
            "video_qualities": [
                {"value": "best", "label": "Best available"},
                {"value": "360p", "label": "360p"},
                {"value": "480p", "label": "480p"},
                {"value": "720p", "label": "720p"},
                {"value": "1080p", "label": "1080p"},
            ],
            "audio_formats": [
                {"value": "mp3", "label": "MP3"},
                {"value": "m4a", "label": "M4A"},
                {"value": "wav", "label": "WAV"},
            ],
            "audio_qualities": [
                {"value": "best", "label": "Best available"},
                {"value": "128", "label": "128 kbps"},
                {"value": "192", "label": "192 kbps"},
                {"value": "256", "label": "256 kbps"},
                {"value": "320", "label": "320 kbps"},
            ],
        }

    options = _extract_available_options(info)
    title = info.get("title") or (insta_meta or {}).get("title") or "Untitled Media"
    uploader = info.get("uploader") or info.get("artist") or info.get("channel") or (insta_meta or {}).get("uploader")
    thumbnail = info.get("thumbnail") or (insta_meta or {}).get("thumbnail_url")
    duration = info.get("duration") or (insta_meta or {}).get("duration")

    return {
        "title": title,
        "uploader": uploader,
        "album": info.get("album"),
        "platform": platform_info["platform"],
        "platform_name": platform_info["platform_name"],
        "thumbnail_url": thumbnail,
        "duration": int(duration) if isinstance(duration, (int, float)) else None,
        "is_playlist": False,
        "supports_download": platform_info["supports_download"],
        "drm_protected": False,
        "filesize_approx": info.get("filesize_approx") or info.get("filesize"),
        "ext": info.get("ext"),
        "source_method": (insta_meta or {}).get("source_method") or "yt-dlp",
        **options,
    }
