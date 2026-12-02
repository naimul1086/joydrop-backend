import ipaddress
import socket
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator

ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
    "0.0.0.0",
}

VIDEO_FORMATS = {"mp4", "webm", "best"}
AUDIO_FORMATS = {"mp3", "m4a", "wav"}


class URLValidationError(ValueError):
    """Raised when a submitted URL fails validation or SSRF protection."""


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True

    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_safe_url(raw_url: str, resolve_dns: bool = True) -> str:
    if not isinstance(raw_url, str):
        raise URLValidationError("URL must be a string.")

    cleaned = raw_url.strip()
    if not cleaned:
        raise URLValidationError("Please enter a media URL.")
    if len(cleaned) > 2048:
        raise URLValidationError("URL exceeds maximum allowed length.")
    if any(ch in cleaned for ch in ("\n", "\r", "\t", "\x00")):
        raise URLValidationError("URL contains invalid control characters.")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise URLValidationError("Only http and https URLs are supported.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise URLValidationError("URL is missing a valid hostname.")

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise URLValidationError("Local and internal network addresses are not permitted.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        if _is_forbidden_ip(hostname):
            raise URLValidationError("Private or reserved IP addresses are not permitted.")
        return cleaned
    except ValueError:
        pass

    # Hostname must look like a real domain (contain at least one dot)
    if "." not in hostname:
        raise URLValidationError("URL hostname must be a valid public domain.")

    if resolve_dns:
        try:
            addr_info = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
            for _, _, _, _, sockaddr in addr_info:
                ip_addr = sockaddr[0]
                if _is_forbidden_ip(ip_addr):
                    raise URLValidationError("Target domain resolves to a restricted network address.")
        except socket.gaierror:
            # Allow extraction layer to report unreachable/unsupported hostnames cleanly,
            # while still blocking obvious private literals above.
            pass

    return cleaned


class URLRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        return validate_safe_url(v)


class DownloadRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    media_type: Literal["video", "audio"] = "video"
    format: str = "best"
    quality: str = "best"
    embed_thumbnail: bool = True

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        return validate_safe_url(v)

    @field_validator("format", "quality")
    @classmethod
    def normalize_lower(cls, v: str) -> str:
        return v.strip().lower()

    @model_validator(mode="after")
    def validate_format_for_media_type(self):
        if self.media_type == "video" and self.format not in VIDEO_FORMATS:
            raise ValueError("Video format must be one of: mp4, webm, best.")
        if self.media_type == "audio" and self.format not in AUDIO_FORMATS:
            raise ValueError("Audio format must be one of: mp3, m4a, wav.")
        if not self.quality:
            self.quality = "best"
        return self


class BatchItemRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    media_type: Literal["video", "audio"] | None = None
    format: str | None = None
    quality: str | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        return validate_safe_url(v)


class BatchDownloadRequest(BaseModel):
    items: list[BatchItemRequest] = Field(..., min_length=1, max_length=50)
    media_type: Literal["video", "audio"] = "video"
    format: str = "best"
    quality: str = "best"
    embed_thumbnail: bool = True

    @field_validator("format", "quality")
    @classmethod
    def normalize_lower(cls, v: str) -> str:
        return v.strip().lower()

    @model_validator(mode="after")
    def validate_defaults(self):
        if self.media_type == "video" and self.format not in VIDEO_FORMATS:
            raise ValueError("Video format must be one of: mp4, webm, best.")
        if self.media_type == "audio" and self.format not in AUDIO_FORMATS:
            raise ValueError("Audio format must be one of: mp3, m4a, wav.")
        return self
