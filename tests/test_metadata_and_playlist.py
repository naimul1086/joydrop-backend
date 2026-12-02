def test_video_and_audio_metadata_extraction(client, monkeypatch):
    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

        def extract_info(self, url, download=False):
            return {
                "title": "Sample Scenic Video",
                "uploader": "Creator Studio",
                "thumbnail": "https://cdn.example.com/thumb.jpg",
                "duration": 185,
                "filesize_approx": 15728640,
                "ext": "mp4",
                "formats": [
                    {"vcodec": "avc1", "acodec": "none", "ext": "mp4", "height": 720},
                    {"vcodec": "avc1", "acodec": "none", "ext": "mp4", "height": 1080},
                    {"vcodec": "none", "acodec": "mp4a", "ext": "m4a", "abr": 192},
                ],
            }

    monkeypatch.setattr("app.services.metadata_service.yt_dlp.YoutubeDL", FakeYDL)

    resp = client.post("/api/v1/info", json={"url": "https://www.youtube.com/watch?v=abc123"})
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["title"] == "Sample Scenic Video"
    assert data["platform"] == "youtube"
    assert data["duration"] == 185
    assert any(q["value"] == "1080p" for q in data["video_qualities"])
    assert any(f["value"] == "mp3" for f in data["audio_formats"])
    assert any(q["value"] == "192" for q in data["audio_qualities"])


def test_playlist_metadata_endpoint(client, monkeypatch):
    class FakePlaylistYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return False

        def extract_info(self, url, download=False):
            return {
                "_type": "playlist",
                "title": "Chill Mix",
                "thumbnail": "https://cdn.example.com/pl.jpg",
                "entries": [
                    {"id": "vid1", "title": "Track One", "duration": 210},
                    {"id": "vid2", "title": "Track Two", "duration": 180},
                ],
            }

    monkeypatch.setattr("app.services.playlist_service.yt_dlp.YoutubeDL", FakePlaylistYDL)

    resp = client.post(
        "/api/v1/playlist/info",
        json={"url": "https://www.youtube.com/playlist?list=PL999"},
    )
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["title"] == "Chill Mix"
    assert data["item_count"] == 2
    assert len(data["items"]) == 2
    assert data["items"][0]["url"] == "https://www.youtube.com/watch?v=vid1"
