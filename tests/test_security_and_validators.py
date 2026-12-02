import pytest
from app.utils.validators import URLValidationError, validate_safe_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "ftp://example.com/file.mp4",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://localhost:5000/api/v1/health",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://172.16.0.10/secret",
        "http://192.168.1.1/router",
        "http://[::1]/loopback",
        "http://myservice.internal/hook",
        "https://localhost.localdomain/test",
    ],
)
def test_ssrf_and_invalid_urls_blocked(bad_url):
    with pytest.raises(URLValidationError):
        validate_safe_url(bad_url, resolve_dns=False)


def test_dns_resolving_to_private_ip_blocked(monkeypatch):
    def fake_getaddrinfo(host, port, proto=0):
        return [(2, 1, 6, "", ("127.0.0.1", 0))]

    monkeypatch.setattr("app.utils.validators.socket.getaddrinfo", fake_getaddrinfo)
    with pytest.raises(URLValidationError):
        validate_safe_url("https://rebind.example.com/video", resolve_dns=True)


def test_detect_endpoint_rejects_ssrf_url(client):
    resp = client.post("/api/v1/detect", json={"url": "http://169.254.169.254/latest/meta-data/"})
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_spotify_download_rejected_with_403(client):
    resp = client.post(
        "/api/v1/download",
        json={
            "url": "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
            "media_type": "audio",
            "format": "mp3",
            "quality": "192",
        },
    )
    assert resp.status_code == 403
    assert resp.get_json()["success"] is False
