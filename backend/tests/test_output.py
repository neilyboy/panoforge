from pathlib import Path

import pytest
from PIL import Image

from app.models import Job, JobStatus
from app.stitcher import convert_output, output_dimensions


def test_output_dimensions_are_exact_2_to_1():
    assert output_dimensions(8192) == (8192, 4096)


def test_output_dimensions_enforce_pixel_limit():
    with pytest.raises(ValueError):
        output_dimensions(16384)


def job_for_test(job_id="abc123") -> Job:
    return Job(
        id=job_id,
        name="test",
        status=JobStatus.RUNNING,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
        settings={"target_width": 4096, "strategy": "auto", "hfov": 67.5, "keep_tiff": False},
    )


def test_convert_output_writes_master_preview_and_removes_tiff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import app.stitcher as stitcher

    monkeypatch.setattr(stitcher, "write_photo_sphere_metadata", lambda *args: None)
    output = tmp_path / "output"
    output.mkdir()
    Image.new("RGB", (4000, 2000), (10, 100, 50)).save(output / "panorama.tif", "TIFF")
    job = job_for_test()
    convert_output(job, tmp_path)
    with Image.open(output / "master.jpg") as master:
        assert master.size == (4096, 4096 // 2)
    with Image.open(output / "preview.jpg") as preview:
        assert preview.size[0] <= 2048
        assert preview.size[1] <= 1024
    assert not (output / "panorama.tif").exists()
