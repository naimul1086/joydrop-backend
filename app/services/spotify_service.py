import base64
import logging
import re
import time
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

SPOTIFY_PATH_RE = re.compile(r"/(track|album|playlist|episode|show)/([A-Za-z0-9]+)")

_TOKEN_CACHE: dict[str, object] = {
    "access_token": None,
    "expires_at": 0.0,
}


def _get_spotify_access_token(client_id: str, client_secret: str) -> str | None:
    if not client_id or not client_secret:
        return None

    now = time.time()
    cached_token = _TOKEN_CACHE.get("access_token")
    expires_at = float(_TOKEN_CACHE.get("expires_at") or 0.0)
    if cached_token and now < expires_at - 30:
        return str(cached_token)

    creds = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
    try:
        resp = requests.post(
            "https://accounts.spotify.com/api/token",
            headers={
                "Authorization": f"Basic {creds}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"grant_type": "client_credentials"},
            timeout=10,
        )
        resp.raise_for_status()
        payload = resp.json()
        token = payload.get("access_token")
        expires_in = int(payload.get("expires_in") or 3600)
        if token:
            _TOKEN_CACHE["access_token"] = token
            _TOKEN_CACHE["expires_at"] = now + expires_in
            return token
    except Exception as exc:
        logger.info("Spotify token request failed, falling back to public oEmbed: %s", exc)
    return None


def _extract_spotify_resource(url: str) -> tuple[str | None, str | None]:
    parsed = urlparse(url)
    match = SPOTIFY_PATH_RE.search(parsed.path or "")
    if not match:
        return None, None
    return match.group(1), match.group(2)


def fetch_spotify_metadata(url: str, client_id: str = "", client_secret: str = "") -> dict:
    resource_type, resource_id = _extract_spotify_resource(url)
    token = _get_spotify_access_token(client_id, client_secret)

    if token and resource_type in {"track", "album", "playlist", "episode", "show"} and resource_id:
        try:
            api_resp = requests.get(
                f"https://api.spotify.com/v1/{resource_type}s/{resource_id}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
            )
            if api_resp.ok:
                item = api_resp.json()
                title = item.get("name") or "Spotify Media"
                artists = []
                if "artists" in item and isinstance(item["artists"], list):
                    artists = [a.get("name") for a in item["artists"] if a.get("name")]
                elif "show" in item and isinstance(item["show"], dict):
                    artists = [item["show"].get("name")]
                elif "owner" in item and isinstance(item["owner"], dict):
                    artists = [item["owner"].get("display_name")]

                images = item.get("images") or (item.get("album") or {}).get("images") or []
                thumbnail = images[0].get("url") if images else None
                duration_ms = item.get("duration_ms")
                duration = int(duration_ms / 1000) if duration_ms else None
                external_url = (item.get("external_urls") or {}).get("spotify") or url

                return {
                    "title": title,
                    "uploader": ", ".join([a for a in artists if a]) or "Spotify",
                    "album": (item.get("album") or {}).get("name"),
                    "platform": "spotify",
                    "platform_name": "Spotify",
                    "thumbnail_url": thumbnail,
                    "duration": duration,
                    "supports_download": False,
                    "drm_protected": True,
                    "source_method": "spotify_web_api",
                    "external_links": [
                        {"label": "Open in Spotify", "url": external_url},
                    ],
                    "limitation_notice": (
                        "Spotify streams are DRM-protected. JoyDrop retrieves authorized metadata and artwork "
                        "and provides official streaming links instead of downloading protected audio."
                    ),
                    "video_formats": [],
                    "video_qualities": [],
                    "audio_formats": [],
                    "audio_qualities": [],
                }
        except Exception as exc:
            logger.info("Spotify Web API lookup failed, trying oEmbed fallback: %s", exc)

    # Public oEmbed fallback when credentials are unconfigured or API lookup fails
    try:
        oembed_resp = requests.get(
            "https://open.spotify.com/oembed",
            params={"url": url},
            timeout=10,
        )
        if oembed_resp.ok:
            data = oembed_resp.json()
            return {
                "title": data.get("title") or "Spotify Media",
                "uploader": data.get("provider_name") or "Spotify",
                "album": None,
                "platform": "spotify",
                "platform_name": "Spotify",
                "thumbnail_url": data.get("thumbnail_url"),
                "duration": None,
                "supports_download": False,
                "drm_protected": True,
                "source_method": "spotify_oembed",
                "external_links": [
                    {"label": "Open in Spotify", "url": url},
                ],
                "limitation_notice": (
                    "Spotify streams are DRM-protected. JoyDrop retrieved public oEmbed metadata and artwork; "
                    "use the official link below to listen or purchase."
                ),
                "video_formats": [],
                "video_qualities": [],
                "audio_formats": [],
                "audio_qualities": [],
            }
    except Exception as exc:
        logger.info("Spotify oEmbed fallback failed: %s", exc)

    return {
        "title": "Spotify Track or Album",
        "uploader": "Spotify",
        "album": None,
        "platform": "spotify",
        "platform_name": "Spotify",
        "thumbnail_url": None,
        "duration": None,
        "supports_download": False,
        "drm_protected": True,
        "source_method": "fallback",
        "external_links": [{"label": "Open in Spotify", "url": url}],
        "limitation_notice": (
            "Spotify streams are DRM-protected and cannot be downloaded. "
            "Configure SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET on the server for full metadata."
        ),
        "video_formats": [],
        "video_qualities": [],
        "audio_formats": [],
        "audio_qualities": [],
    }
