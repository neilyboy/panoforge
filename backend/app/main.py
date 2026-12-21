import re
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from .lumina import fetch_floorplans, normalize_base_url, upload_pano
from .models import FrameInfo, Job, JobCreate, JobStatus, LuminaUploadRequest, LuminaUploadResponse
from .stitcher import stitch_job
from .storage import job_dir, list_jobs, load_job, save_job

def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def recover_interrupted_jobs() -> None:
    for job in list_jobs():
        if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
            job.status = JobStatus.FAILED
            job.stage = "Interrupted by restart"
            job.error = "PanoForge restarted while this stitch was queued or running. Start the stitch again."
            job.updated_at = utc_now()
            save_job(job)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    recover_interrupted_jobs()
    yield


app = FastAPI(title="PanoForge", version="0.1.0", lifespan=lifespan)

JPEG_SUFFIXES = {".jpg", ".jpeg"}
RAW_SUFFIXES = {".dng"}
MAX_FRAME_BYTES = 80 * 1024 * 1024


def safe_filename(name: str) -> str:
    base = Path(name or "frame.jpg").name
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return base or "frame.jpg"


def next_frame_index(job: Job) -> int:
    highest = -1
    for frame in job.frames:
        prefix = frame.filename.split("_", 1)[0]
        if prefix.isdigit():
            highest = max(highest, int(prefix))
    return highest + 1


def get_job_or_404(job_id: str) -> Job:
    try:
        return load_job(job_id)
    except (KeyError, ValueError):
        raise HTTPException(404, "Job not found") from None


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/jobs", response_model=list[Job])
def api_list_jobs() -> list[Job]:
    return list_jobs()


@app.post("/api/jobs", response_model=Job, status_code=201)
def create_job(payload: JobCreate) -> Job:
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Job name cannot be blank")
    job_id = uuid.uuid4().hex[:12]
    now = utc_now()
    job = Job(id=job_id, name=name, settings=payload.settings, created_at=now, updated_at=now)
    directory = job_dir(job_id)
    for child in ("frames", "work", "output"):
        (directory / child).mkdir(parents=True, exist_ok=True)
    save_job(job)
    return job


@app.get("/api/jobs/{job_id}", response_model=Job)
def get_job(job_id: str) -> Job:
    return get_job_or_404(job_id)


@app.delete("/api/jobs/{job_id}", status_code=204)
def delete_job(job_id: str) -> None:
    job = get_job_or_404(job_id)
    if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
        raise HTTPException(409, "Wait for the active stitch to finish before deleting the job")
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


@app.post("/api/jobs/{job_id}/frames", response_model=Job)
async def upload_frames(job_id: str, files: list[UploadFile] = File(...)) -> Job:
    job = get_job_or_404(job_id)
    if job.status not in {JobStatus.DRAFT, JobStatus.FAILED, JobStatus.COMPLETED}:
        raise HTTPException(409, "Frames cannot be changed while a stitch is queued or running")
    directory = job_dir(job.id) / "frames"
    directory.mkdir(parents=True, exist_ok=True)
    next_index = next_frame_index(job)
    added_frames = 0
    for upload in files:
        original = safe_filename(upload.filename or "frame.jpg")
        suffix = Path(original).suffix.lower()
        if suffix in RAW_SUFFIXES:
            job.ignored_files.append(f"{original} (DNG raw support is planned; use the paired JPEG for stitching)")
            continue
        if suffix not in JPEG_SUFFIXES:
            job.ignored_files.append(f"{original} (not a JPEG image)")
            continue
        stored = f"{next_index:04d}_{original}"
        next_index += 1
        size = 0
        destination = directory / stored
        try:
            with destination.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_FRAME_BYTES:
                        raise HTTPException(413, f"{original} exceeds the 80MB frame limit")
                    handle.write(chunk)
            width = height = None
            try:
                with Image.open(destination) as image:
                    image.load()
                    width, height = image.size
            except Exception:
                destination.unlink(missing_ok=True)
                job.ignored_files.append(f"{original} (unreadable JPEG)")
                continue
            job.frames.append(FrameInfo(filename=stored, width=width, height=height))
            added_frames += 1
        except Exception:
            destination.unlink(missing_ok=True)
            raise
    if added_frames:
        job.status = JobStatus.DRAFT
        job.stage = "Frames imported"
        job.progress = 0
        job.outputs = {}
        job.quality = {}
        job.error = None
    job.updated_at = utc_now()
    save_job(job)
    return job


@app.delete("/api/jobs/{job_id}/frames", response_model=Job)
def clear_frames(job_id: str) -> Job:
    job = get_job_or_404(job_id)
    if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
        raise HTTPException(409, "Frames cannot be changed while stitching")
    frames_dir = job_dir(job.id) / "frames"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    job.frames = []
    job.ignored_files = []
    job.outputs = {}
    job.quality = {}
    job.status = JobStatus.DRAFT
    job.stage = "Frames cleared"
    job.progress = 0
    job.error = None
    job.updated_at = utc_now()
    save_job(job)
    return job


@app.post("/api/jobs/{job_id}/stitch", response_model=Job)
def start_stitch(job_id: str, background_tasks: BackgroundTasks) -> Job:
    job = get_job_or_404(job_id)
    if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
        return job
    if len([frame for frame in job.frames if frame.used]) < 6:
        raise HTTPException(400, "At least 6 usable JPEG frames are required")
    background_tasks.add_task(stitch_job, job_id)
    job.status = JobStatus.QUEUED
    job.stage = "Queued"
    job.progress = 1
    job.error = None
    job.updated_at = utc_now()
    save_job(job)
    return job


@app.get("/api/jobs/{job_id}/output/{filename}")
def job_output(job_id: str, filename: str):
    get_job_or_404(job_id)
    allowed = {
        "master.jpg": ("output/master.jpg", "image/jpeg"),
        "preview.jpg": ("output/preview.jpg", "image/jpeg"),
        "panorama.tif": ("output/panorama.tif", "image/tiff"),
        "pipeline.log": ("work/pipeline.log", "text/plain"),
    }
    if filename not in allowed:
        raise HTTPException(404, "Output not found")
    relative, media_type = allowed[filename]
    path = job_dir(job_id) / relative
    if not path.exists():
        raise HTTPException(404, "Output not found")
    if filename == "pipeline.log":
        return PlainTextResponse(path.read_text(errors="replace"))
    return FileResponse(path, media_type=media_type)


@app.get("/api/lumina/floorplans")
async def lumina_floorplans(base_url: str = Query(...)) -> list[dict]:
    try:
        return await fetch_floorplans(base_url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Could not reach Lumina: {exc}") from exc


@app.post("/api/jobs/{job_id}/lumina", response_model=LuminaUploadResponse)
async def upload_to_lumina(job_id: str, payload: LuminaUploadRequest) -> LuminaUploadResponse:
    job = get_job_or_404(job_id)
    if job.status != JobStatus.COMPLETED:
        raise HTTPException(409, "The panorama has not finished stitching")
    master = job_dir(job.id) / "output" / "master.jpg"
    if not master.exists():
        raise HTTPException(404, "Stitched master JPEG not found")
    try:
        normalize_base_url(payload.base_url)
        result = await upload_pano(payload.base_url, master, payload.floorplan_id, payload.room_id)
        return LuminaUploadResponse(**result)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Lumina upload failed: {exc}") from exc


backend_dir = Path(__file__).resolve().parents[1]
static_candidates = [backend_dir / "static", backend_dir.parent / "frontend" / "dist"]
static_dir = next((path for path in static_candidates if path.exists()), None)
if static_dir:
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
