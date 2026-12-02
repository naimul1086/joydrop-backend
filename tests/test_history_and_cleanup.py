import os
from pathlib import Path
import time

from app.utils.cleanup import cleanup_expired_temp_dirs


def test_history_crud_and_session_isolation(client):
    # Session A creates a job
    resp_a = client.post(
        "/api/v1/download",
        json={
            "url": "https://www.youtube.com/watch?v=sessionA",
            "media_type": "video",
            "format": "mp4",
            "quality": "720p",
        },
    )
    assert resp_a.status_code == 202
    session_a = resp_a.headers["X-Session-ID"]
    job_a = resp_a.get_json()["data"]["job_id"]

    # Session B creates a separate job
    resp_b = client.post(
        "/api/v1/download",
        json={
            "url": "https://vimeo.com/999888",
            "media_type": "audio",
            "format": "mp3",
            "quality": "192",
        },
    )
    assert resp_b.status_code == 202
    session_b = resp_b.headers["X-Session-ID"]
    assert session_a != session_b

    # Session B cannot view or cancel Session A's job
    forbidden_job = client.get(f"/api/v1/jobs/{job_a}", headers={"X-Session-ID": session_b})
    assert forbidden_job.status_code == 404

    forbidden_cancel = client.post(f"/api/v1/jobs/{job_a}/cancel", headers={"X-Session-ID": session_b})
    assert forbidden_cancel.status_code == 404

    # History isolation
    hist_a = client.get("/api/v1/history", headers={"X-Session-ID": session_a}).get_json()["data"]["items"]
    hist_b = client.get("/api/v1/history", headers={"X-Session-ID": session_b}).get_json()["data"]["items"]
    assert len(hist_a) == 1
    assert hist_a[0]["download_id"] == job_a
    assert len(hist_b) == 1
    assert hist_b[0]["download_id"] != job_a

    # Session B cannot delete Session A's history item
    del_forbidden = client.delete(f"/api/v1/history/{job_a}", headers={"X-Session-ID": session_b})
    assert del_forbidden.status_code == 404

    # Session A can delete its own entry and clear history
    del_ok = client.delete(f"/api/v1/history/{job_a}", headers={"X-Session-ID": session_a})
    assert del_ok.status_code == 200
    assert client.get("/api/v1/history", headers={"X-Session-ID": session_a}).get_json()["data"]["items"] == []

    clear_b = client.delete("/api/v1/history", headers={"X-Session-ID": session_b})
    assert clear_b.status_code == 200
    assert client.get("/api/v1/history", headers={"X-Session-ID": session_b}).get_json()["data"]["items"] == []


def test_expired_temp_directory_cleanup(tmp_path):
    stale_dir = tmp_path / "stale_job_123"
    fresh_dir = tmp_path / "fresh_job_456"
    stale_dir.mkdir()
    fresh_dir.mkdir()
    (stale_dir / "temp.mp4").write_bytes(b"old")
    (fresh_dir / "temp.mp4").write_bytes(b"new")

    old_time = time.time() - 3600
    os.utime(stale_dir, (old_time, old_time))

    removed = cleanup_expired_temp_dirs(str(tmp_path), ttl_seconds=600)
    assert removed == 1
    assert not stale_dir.exists()
    assert fresh_dir.exists()
