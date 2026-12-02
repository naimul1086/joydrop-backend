from pathlib import Path
from app.extensions import db
from app.models.download import DownloadJob
from app.services.downloader import run_download_job


def test_single_download_progress_and_file_delivery(app, client, monkeypatch):
    def fake_video_download(url, opts):
        out_dir = Path(opts["outtmpl"]).parent
        out_file = out_dir / "sample_video.mp4"
        out_file.write_bytes(b"FAKE_MP4_DATA_CONTENT")
        hook = opts["progress_hooks"][0]
        hook(
            {
                "status": "downloading",
                "downloaded_bytes": 10,
                "total_bytes": 21,
                "speed": 1000,
                "eta": 1,
            }
        )
        hook({"status": "finished"})
        return {
            "title": "Sample Video",
            "thumbnail": "https://cdn.example.com/t.jpg",
            "height": 1080,
            "fps": 60,
            "vcodec": "avc1",
            "acodec": "mp4a",
        }

    monkeypatch.setattr(
        "app.services.downloader.execute_video_download", fake_video_download
    )

    create_resp = client.post(
        "/api/v1/download",
        json={
            "url": "https://www.youtube.com/watch?v=xyz123",
            "media_type": "video",
            "format": "mp4",
            "quality": "720p",
        },
    )
    assert create_resp.status_code == 202
    session_id = create_resp.headers["X-Session-ID"]
    job_id = create_resp.get_json()["data"]["job_id"]

    # Run job synchronously in test harness
    run_download_job(app, job_id)

    status_resp = client.get(
        f"/api/v1/jobs/{job_id}", headers={"X-Session-ID": session_id}
    )
    assert status_resp.status_code == 200
    job_data = status_resp.get_json()["data"]
    assert job_data["status"] == "completed"
    assert job_data["progress"] == 100.0
    assert job_data["file_size"] == len(b"FAKE_MP4_DATA_CONTENT")
    assert job_data["actual_resolution"] == "1080p"
    assert job_data["fps"] == 60.0

    # Deliver file and verify cleanup-on-delivery removes temp folder
    file_resp = client.get(
        f"/api/v1/jobs/{job_id}/file", headers={"X-Session-ID": session_id}
    )
    assert file_resp.status_code == 200
    assert file_resp.data == b"FAKE_MP4_DATA_CONTENT"
    file_resp.close()

    job_dir = Path(app.config["TEMP_STORAGE_DIR"]) / job_id
    assert not job_dir.exists()


def test_batch_download_and_cancellation(client):
    batch_resp = client.post(
        "/api/v1/batch",
        json={
            "items": [
                {"url": "https://www.youtube.com/watch?v=111"},
                {"url": "https://open.spotify.com/track/222"},
                {"url": "https://vimeo.com/333"},
            ],
            "media_type": "audio",
            "format": "mp3",
            "quality": "192",
        },
    )
    assert batch_resp.status_code == 202
    session_id = batch_resp.headers["X-Session-ID"]
    data = batch_resp.get_json()["data"]
    assert len(data["jobs"]) == 2
    assert len(data["skipped"]) == 1

    first_job_id = data["jobs"][0]["job_id"]
    cancel_resp = client.post(
        f"/api/v1/jobs/{first_job_id}/cancel",
        headers={"X-Session-ID": session_id},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.get_json()["data"]["status"] == "cancelled"
