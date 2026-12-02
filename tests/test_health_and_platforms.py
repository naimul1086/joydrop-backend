def test_health_endpoint(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["success"] is True
    assert payload["data"]["status"] == "ok"
    assert payload["data"]["database"] == "connected"
    assert "ffmpeg_available" in payload["data"]


def test_platforms_endpoint(client):
    resp = client.get("/api/v1/platforms")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["success"] is True
    platform_ids = {p["id"] for p in payload["data"]["platforms"]}
    assert {"youtube", "tiktok", "instagram", "spotify", "other"}.issubset(platform_ids)


def test_detect_supported_platforms(client):
    cases = [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", True, False),
        ("https://www.youtube.com/playlist?list=PL123456", "youtube", True, True),
        ("https://www.tiktok.com/@creator/video/1234567890", "tiktok", True, False),
        ("https://www.instagram.com/reel/ABC123xyz/", "instagram", True, False),
        ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC", "spotify", False, False),
        ("https://example.org/videos/sample.mp4", "other", True, False),
    ]

    for url, expected_platform, expected_dl, expected_pl in cases:
        resp = client.post("/api/v1/detect", json={"url": url})
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert data["platform"] == expected_platform
        assert data["supports_download"] is expected_dl
        assert data["is_playlist_hint"] is expected_pl
