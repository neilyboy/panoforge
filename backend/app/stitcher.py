import asyncio
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from .models import Job, JobStatus
from .positions import control_point_stats, inject_positions, position_plan
from .storage import job_dir, load_job, save_job

STITCH_LOCK = asyncio.Lock()
MAX_OUTPUT_PIXELS = 110_000_000


class PipelineFailure(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def update_job(job: Job, *, stage: str | None = None, progress: int | None = None,
               status: JobStatus | None = None, error: str | None = None) -> Job:
    if stage is not None:
        job.stage = stage
    if progress is not None:
        job.progress = progress
    if status is not None:
        job.status = status
    job.error = error
    job.updated_at = utc_now()
    save_job(job)
    return job


def frame_paths(job: Job) -> list[str]:
    return [f"frames/{frame.filename}" for frame in job.frames if frame.used]


def append_log(directory: Path, text: str) -> None:
    log_path = directory / "work" / "pipeline.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", errors="replace") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


async def run_command(job: Job, args: list[str], cwd: Path, stage: str) -> str:
    directory = job_dir(job.id)
    append_log(directory, f"\n$ {' '.join(args)}")
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await process.communicate()
    except FileNotFoundError as exc:
        raise PipelineFailure(f"{stage}: required tool '{args[0]}' is not installed") from exc
    output = stdout.decode(errors="replace")
    append_log(directory, output)
    if process.returncode != 0:
        tail = "\n".join(output.splitlines()[-8:])
        raise PipelineFailure(f"{stage} failed ({args[0]} exited {process.returncode})\n{tail}")
    return output


def output_dimensions(width: int) -> tuple[int, int]:
    height = width // 2
    if width * height > MAX_OUTPUT_PIXELS:
        raise ValueError("target size exceeds the safety limit")
    return width, height


def write_photo_sphere_metadata(jpeg_path: Path, width: int, height: int) -> None:
    exiftool = shutil.which("exiftool")
    if not exiftool:
        return
    args = [
        exiftool,
        "-overwrite_original",
        "-XMP-GPano:UsePanoramaViewer=True",
        "-XMP-GPano:ProjectionType=equirectangular",
        f"-XMP-GPano:CroppedAreaImageWidthPixels={width}",
        f"-XMP-GPano:CroppedAreaImageHeightPixels={height}",
        f"-XMP-GPano:FullPanoWidthPixels={width}",
        f"-XMP-GPano:FullPanoHeightPixels={height}",
        "-XMP-GPano:CroppedAreaLeftPixels=0",
        "-XMP-GPano:CroppedAreaTopPixels=0",
        str(jpeg_path),
    ]
    # Metadata is useful but non-fatal: some minimal systems omit exiftool.
    import subprocess
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)


def convert_output(job: Job, directory: Path) -> None:
    width, height = output_dimensions(job.settings.target_width)
    tiff_path = directory / "output" / "panorama.tif"
    if not tiff_path.exists():
        raise PipelineFailure("blending finished without producing panorama.tif")
    master_path = directory / "output" / "master.jpg"
    preview_path = directory / "output" / "preview.jpg"
    with Image.open(tiff_path) as source:
        image = source.convert("RGB")
        if image.size != (width, height):
            image = image.resize((width, height), Image.Resampling.LANCZOS)
        image.save(master_path, "JPEG", quality=91, optimize=True, progressive=True)
        preview = image.copy()
        preview.thumbnail((2048, 1024), Image.Resampling.LANCZOS)
        preview.save(preview_path, "JPEG", quality=86, optimize=True, progressive=True)
    write_photo_sphere_metadata(master_path, width, height)
    if not job.settings.keep_tiff:
        tiff_path.unlink(missing_ok=True)


def cleanup_remapped_frames(directory: Path) -> None:
    for path in (directory / "work").glob("remap*.tif"):
        try:
            path.unlink()
        except OSError:
            pass


async def stitch_job(job_id: str) -> None:
    try:
        job = load_job(job_id)
    except KeyError:
        return
    update_job(job, stage="Waiting for stitch worker", progress=5, status=JobStatus.QUEUED, error=None)
    async with STITCH_LOCK:
        try:
            job = load_job(job_id)
            update_job(job, stage="Preparing project", progress=8, status=JobStatus.RUNNING, error=None)
            directory = job_dir(job.id)
            work = directory / "work"
            output = directory / "output"
            work.mkdir(parents=True, exist_ok=True)
            output.mkdir(parents=True, exist_ok=True)
            (directory / "work" / "pipeline.log").write_text("")
            cleanup_remapped_frames(directory)
            frames = frame_paths(job)
            if len(frames) < 6:
                raise PipelineFailure("at least 6 usable JPEG frames are required for a spherical stitch")
            width, _height = output_dimensions(job.settings.target_width)

            project = work / "project.pto"
            await run_command(
                job,
                ["pto_gen", "-o", str(project.relative_to(directory)), "-p", "0", "-f", str(job.settings.hfov), *frames],
                directory,
                "project generation",
            )
            positions = position_plan(job.settings.strategy, len(frames))
            if positions:
                inject_positions(project, positions)
                update_job(job, stage="Seeded capture positions", progress=14)
            else:
                update_job(job, stage="Generated Hugin project", progress=14)

            await run_command(
                job,
                [
                    "cpfind",
                    "--prealigned" if positions else "--multirow",
                    "--celeste",
                    "--ncores", str(max(1, min(8, os.cpu_count() or 1))),
                    "-o", "work/control-points.pto",
                    "work/project.pto",
                ],
                directory,
                "control point detection",
            )
            update_job(job, stage="Control points detected", progress=42)

            await run_command(
                job,
                ["cpclean", "-o", "work/clean.pto", "work/control-points.pto"],
                directory,
                "control point cleanup",
            )
            update_job(job, stage="Control points cleaned", progress=50)

            await run_command(
                job,
                ["autooptimiser", "-a", "-m", "-l", "-s", "-o", "work/optimized.pto", "work/clean.pto"],
                directory,
                "alignment optimization",
            )
            update_job(job, stage="Alignment optimized", progress=62)

            await run_command(
                job,
                [
                    "pano_modify",
                    "-p", "2",
                    "--fov=360x180",
                    f"--canvas={width}x{width // 2}",
                    "--output-type=NORMAL",
                    "--output-cropped-tiff",
                    "--ldr-file=TIF",
                    "--ldr-compression=DEFLATE",
                    "--blender=ENBLEND",
                    "-o", "work/final.pto",
                    "work/optimized.pto",
                ],
                directory,
                "output canvas setup",
            )
            update_job(job, stage="Remapping frames", progress=70)

            await run_command(
                job,
                ["nona", "-m", "TIFF_m", "-o", "work/remap", "work/final.pto", *frames],
                directory,
                "frame remapping",
            )
            remapped = sorted((directory / "work").glob("remap*.tif"))
            if len(remapped) != len(frames):
                raise PipelineFailure(f"nona produced {len(remapped)} remapped frames for {len(frames)} inputs")
            update_job(job, stage="Blending panorama", progress=84)

            await run_command(
                job,
                [
                    "enblend",
                    "--compression=deflate",
                    "-f", f"{width}x{width // 2}+0+0",
                    "-o", "output/panorama.tif",
                    *[str(path.relative_to(directory)) for path in remapped],
                ],
                directory,
                "panorama blending",
            )
            update_job(job, stage="Exporting JPEG and metadata", progress=93)
            convert_output(job, directory)
            cleanup_remapped_frames(directory)

            stats = control_point_stats(work / "final.pto", len(frames))
            stats["orphan_frames"] = [index + 1 for index in stats["orphan_frames"]]
            stats.update({
                "frames": len(frames),
                "output_width": width,
                "output_height": width // 2,
                "strategy": job.settings.strategy.value,
            })
            job.quality = stats
            job.outputs = {
                "master": f"/api/jobs/{job.id}/output/master.jpg",
                "preview": f"/api/jobs/{job.id}/output/preview.jpg",
                "log": f"/api/jobs/{job.id}/output/pipeline.log",
            }
            if job.settings.keep_tiff:
                job.outputs["tiff"] = f"/api/jobs/{job.id}/output/panorama.tif"
            update_job(job, stage="Completed", progress=100, status=JobStatus.COMPLETED, error=None)
        except Exception as exc:
            try:
                job = load_job(job_id)
                update_job(job, stage="Failed", progress=100, status=JobStatus.FAILED, error=str(exc))
            except Exception:
                pass
