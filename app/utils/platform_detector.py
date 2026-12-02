from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class PlatformInfo:
    id: str
    name: str
    supports_download: bool
    supports_playlist: bool
    note: str | None = None


SUPPORTED_PLATFORMS: list[dict] = [
    {"id": "youtube", "name": "YouTube", "supports_download": True, "supports_playlist": True, "note": "Videos, Shorts, Audio, and Playlists"},
    {"id": "facebook", "name": "Facebook", "supports_download": True, "supports_playlist": False, "note": "Public Facebook videos and Reels"},
    {"id": "instagram", "name": "Instagram", "supports_download": True, "supports_playlist": False, "note": "Public Reels, Posts, and IGTV"},
    {"id": "tiktok", "name": "TikTok", "supports_download": True, "supports_playlist": False, "note": "Public TikTok videos"},
    {"id": "twitter", "name": "Twitter / X", "supports_download": True, "supports_playlist": False, "note": "Public video posts"},
    {"id": "reddit", "name": "Reddit", "supports_download": True, "supports_playlist": False, "note": "Reddit-hosted videos"},
    {"id": "pinterest", "name": "Pinterest", "supports_download": True, "supports_playlist": False, "note": "Public video pins"},
    {"id": "vimeo", "name": "Vimeo", "supports_download": True, "supports_playlist": True, "note": "Public Vimeo videos and showcases"},
    {"id": "dailymotion", "name": "Dailymotion", "supports_download": True, "supports_playlist": True, "note": "Public Dailymotion videos and playlists"},
    {"id": "soundcloud", "name": "SoundCloud", "supports_download": True, "supports_playlist": True, "note": "Public tracks and playlists"},
    {"id": "spotify", "name": "Spotify", "supports_download": False, "supports_playlist": False, "note": "Metadata, artwork, and official streaming links only (DRM-protected audio is not downloaded)"},
    {"id": "other", "name": "Other Website", "supports_download": True, "supports_playlist": True, "note": "Supported via yt-dlp extractors where permitted"},
]

_DOMAIN_RULES: list[tuple[tuple[str, ...], PlatformInfo]] = [
    (
        ("youtube.com", "youtu.be", "music.youtube.com"),
        PlatformInfo("youtube", "YouTube", True, True),
    ),
    (
        ("facebook.com", "fb.watch", "fb.com"),
        PlatformInfo("facebook", "Facebook", True, False),
    ),
    (
        ("instagram.com", "instagr.am"),
        PlatformInfo("instagram", "Instagram", True, False),
    ),
    (
        ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com"),
        PlatformInfo("tiktok", "TikTok", True, False),
    ),
    (
        ("twitter.com", "x.com", "t.co"),
        PlatformInfo("twitter", "Twitter / X", True, False),
    ),
    (
        ("reddit.com", "redd.it", "v.redd.it"),
        PlatformInfo("reddit", "Reddit", True, False),
    ),
    (
        ("pinterest.com", "pin.it"),
        PlatformInfo("pinterest", "Pinterest", True, False),
    ),
    (
        ("vimeo.com", "player.vimeo.com"),
        PlatformInfo("vimeo", "Vimeo", True, True),
    ),
    (
        ("dailymotion.com", "dai.ly"),
        PlatformInfo("dailymotion", "Dailymotion", True, True),
    ),
    (
        ("soundcloud.com", "on.soundcloud.com"),
        PlatformInfo("soundcloud", "SoundCloud", True, True),
    ),
    (
        ("open.spotify.com", "spotify.link", "spotify.com"),
        PlatformInfo(
            "spotify",
            "Spotify",
            False,
            False,
            "Spotify streams are DRM-protected. JoyDrop displays authorized metadata, artwork, and official Spotify links.",
        ),
    ),
]


def _matches_domain(hostname: str, domains: tuple[str, ...]) -> bool:
    host = hostname.lower().rstrip(".")
    for domain in domains:
        if host == domain or host.endswith("." + domain):
            return True
    return False


def detect_platform(url: str) -> dict:
    parsed = urlparse(url.strip())
    hostname = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    query = parse_qs(parsed.query or "")

    matched = PlatformInfo("other", "Supported Website", True, True)
    for domains, info in _DOMAIN_RULES:
        if _matches_domain(hostname, domains):
            matched = info
            break

    is_playlist_hint = False
    if matched.id == "youtube":
        if "list" in query or "/playlist" in path:
            is_playlist_hint = True
    elif matched.id == "soundcloud" and "/sets/" in path:
        is_playlist_hint = True
    elif matched.id == "vimeo" and ("/showcase/" in path or "/channels/" in path):
        is_playlist_hint = True
    elif matched.id == "dailymotion" and "/playlist/" in path:
        is_playlist_hint = True

    return {
        "platform": matched.id,
        "platform_name": matched.name,
        "supports_download": matched.supports_download,
        "supports_playlist": matched.supports_playlist,
        "is_playlist_hint": is_playlist_hint,
        "note": matched.note,
    }
