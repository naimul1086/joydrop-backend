import logging
import re
from urllib.parse import urlparse

import instaloader

logger = logging.getLogger(__name__)

INSTAGRAM_SHORTCODE_RE = re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def extract_shortcode(url: str) -> str | None:
    parsed = urlparse(url)
    match = INSTAGRAM_SHORTCODE_RE.search(parsed.path or "")
    return match.group(1) if match else None


def fetch_instagram_metadata(url: str, session_user: str = "") -> dict | None:
    """Retrieve public Instagram post/reel metadata using Instaloader where permitted."""
    shortcode = extract_shortcode(url)
    if not shortcode:
        return None

    try:
        loader = instaloader.Instaloader(
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            download_geotags=False,
            download_comments=False,
            save_metadata=False,
            quiet=True,
        )
        if session_user:
            try:
                loader.load_session_from_file(session_user)
            except Exception as exc:
                logger.info("Optional Instaloader session load skipped: %s", exc)

        post = instaloader.Post.from_shortcode(loader.context, shortcode)
        caption = (post.caption or "").strip().splitlines()[0] if post.caption else ""
        title = caption[:120] if caption else f"Instagram post by @{post.owner_username}"

        return {
            "title": title,
            "uploader": f"@{post.owner_username}" if post.owner_username else "Instagram",
            "thumbnail_url": post.url,
            "duration": int(post.video_duration) if getattr(post, "video_duration", None) else None,
            "is_video": bool(post.is_video),
            "source_method": "instaloader",
        }
    except Exception as exc:
        logger.info("Instaloader public metadata lookup unavailable (%s); falling back to yt-dlp.", exc)
        return None
