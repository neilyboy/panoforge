import json
import os
import tempfile
from pathlib import Path

from .models import Job

DATA_DIR = Path(os.environ.get("PANOFORGE_DATA", "data")).resolve()


def jobs_dir() -> Path:
    path = DATA_DIR / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_dir(job_id: str) -> Path:
    if not job_id or any(part in job_id for part in ("/", "\\", "..")):
        raise ValueError("invalid job id")
    return jobs_dir() / job_id


def job_file(job_id: str) -> Path:
    return job_dir(job_id) / "job.json"


def save_job(job: Job) -> None:
    directory = job_dir(job.id)
    directory.mkdir(parents=True, exist_ok=True)
    payload = job.model_dump(mode="json")
    fd, temporary = tempfile.mkstemp(prefix="job-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        os.replace(temporary, directory / "job.json")
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_job(job_id: str) -> Job:
    path = job_file(job_id)
    if not path.exists():
        raise KeyError(job_id)
    return Job.model_validate(json.loads(path.read_text()))


def list_jobs() -> list[Job]:
    rows = []
    for path in jobs_dir().iterdir():
        if not path.is_dir():
            continue
        try:
            rows.append(load_job(path.name))
        except Exception:
            continue
    return sorted(rows, key=lambda job: job.created_at, reverse=True)
