from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import storage
from app.main import app
from app.models import JobStatus


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path / "data")
    return TestClient(app)


def jpeg_bytes(width=320, height=240, color=(20, 120, 80)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG")
    return buffer.getvalue()


def test_job_import_and_clear(client: TestClient):
    response = client.post("/api/jobs", json={"name": "Kitchen", "settings": {"target_width": 4096, "strategy": "auto", "hfov": 67.5, "keep_tiff": False}})
    assert response.status_code == 201
    job = response.json()
    assert job["status"] == "draft"

    files = [
        ("files", ("frame one.jpg", jpeg_bytes(), "image/jpeg")),
        ("files", ("scan.dng", b"raw", "application/octet-stream")),
    ]
    response = client.post(f"/api/jobs/{job['id']}/frames", files=files)
    assert response.status_code == 200
    uploaded = response.json()
    assert len(uploaded["frames"]) == 1
    assert uploaded["frames"][0]["width"] == 320
    assert len(uploaded["ignored_files"]) == 1
    assert "DNG" in uploaded["ignored_files"][0]

    response = client.delete(f"/api/jobs/{job['id']}/frames")
    assert response.status_code == 200
    assert response.json()["frames"] == []


def test_skipped_invalid_jpeg_does_not_cause_overwrite(client: TestClient):
    response = client.post("/api/jobs", json={"name": "Overwrite safety"})
    job = response.json()
    first = [
        ("files", ("bad.jpg", b"not a jpeg", "image/jpeg")),
        ("files", ("same.jpg", jpeg_bytes(), "image/jpeg")),
    ]
    response = client.post(f"/api/jobs/{job['id']}/frames", files=first)
    assert response.status_code == 200
    assert len(response.json()["frames"]) == 1

    second = [("files", ("same.jpg", jpeg_bytes(color=(90, 20, 20)), "image/jpeg"))]
    response = client.post(f"/api/jobs/{job['id']}/frames", files=second)
    assert response.status_code == 200
    filenames = [frame["filename"] for frame in response.json()["frames"]]
    assert len(filenames) == 2
    assert len(set(filenames)) == 2


def test_truncated_jpeg_is_skipped(client: TestClient):
    response = client.post("/api/jobs", json={"name": "Truncated frame"})
    job = response.json()
    truncated = jpeg_bytes()[:900]
    files = [("files", ("truncated.jpg", truncated, "image/jpeg"))]
    response = client.post(f"/api/jobs/{job['id']}/frames", files=files)
    assert response.status_code == 200
    assert response.json()["frames"] == []
    assert "unreadable JPEG" in response.json()["ignored_files"][0]


def test_raw_only_import_preserves_completed_output(client: TestClient):
    response = client.post("/api/jobs", json={"name": "Completed job"})
    job = response.json()
    stored = storage.load_job(job["id"])
    stored.status = JobStatus.COMPLETED
    stored.outputs = {"master": "/api/jobs/test/output/master.jpg"}
    storage.save_job(stored)

    files = [("files", ("scan.dng", b"raw", "application/octet-stream"))]
    response = client.post(f"/api/jobs/{job['id']}/frames", files=files)
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["outputs"]["master"].endswith("master.jpg")


def test_blank_job_name_is_rejected(client: TestClient):
    response = client.post("/api/jobs", json={"name": "   "})
    assert response.status_code == 422


def test_missing_job_is_404(client: TestClient):
    assert client.get("/api/jobs/nope").status_code == 404


def test_output_path_is_strictly_whitelisted(client: TestClient):
    response = client.post("/api/jobs", json={"name": "Output safety"})
    job = response.json()
    assert client.get(f"/api/jobs/{job['id']}/output/../job.json").status_code == 404
    assert client.get(f"/api/jobs/{job['id']}/output/master.jpg").status_code == 404


def test_lumina_rejects_embedded_credentials(client: TestClient):
    response = client.get("/api/lumina/floorplans", params={"base_url": "http://user:pass@example.invalid"})
    assert response.status_code == 400
