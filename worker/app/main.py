"""FastAPI entry point and job endpoints."""

import importlib.util
import json
import logging
import shutil
import subprocess
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from app.config import get_settings
from app.jobs import JobManager, JobOptions
from app.planner.planner import semantic_validate
from app.planner.schema import Plan
from app.utils.errors import InputError, PlanError
from app.utils.ffprobe import probe_media
from app.utils.logging import configure_logging
from app.utils.pdf import render_pdf_page

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)
manager = JobManager(settings)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    manager.start()
    try:
        yield
    finally:
        manager.stop()


app = FastAPI(title="Teacher Annotation Video Worker", version="0.1.0", lifespan=lifespan)


@app.get("/", include_in_schema=False)
def upload_page() -> FileResponse:
    page = Path(__file__).parent / "static" / "index.html"
    return FileResponse(page, media_type="text/html; charset=utf-8")


async def _save_upload(upload: UploadFile, destination: Path, limit: int, label: str) -> int:
    total = 0
    try:
        with destination.open("wb") as out:
            while chunk := await upload.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    destination.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail=f"{label} exceeds the upload size limit")
                out.write(chunk)
    except HTTPException:
        raise
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=507, detail="Insufficient storage for this upload") from exc
    return total


def _extension(upload: UploadFile, allowed: set[str], label: str) -> str:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=415, detail=f"Unsupported {label} file type")
    return suffix


@app.post("/jobs", status_code=202)
async def create_job(
    image: UploadFile = File(...),
    audio: UploadFile = File(...),
    options: str | None = Form(default=None),
    page_number: int = Form(default=1, ge=1),
) -> JSONResponse:
    image_ext = _extension(image, {".png", ".jpg", ".jpeg", ".pdf"}, "question file")
    audio_ext = _extension(audio, {".mp3", ".mpeg", ".mp2", ".mpga", ".wav", ".m4a", ".ogg"}, "audio")
    if options:
        try:
            options_model = JobOptions.model_validate(json.loads(options))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise HTTPException(status_code=400, detail="Options must be valid JSON matching the supported fields") from exc
    else:
        options_model = JobOptions(fps=settings.fps, max_write_speed=settings.max_write_speed)
    settings.job_root.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex
    directory = settings.job_root / job_id
    directory.mkdir(parents=True, exist_ok=False)
    source_path = directory / f"input-question{image_ext}"
    image_path = directory / "input-question.png" if image_ext == ".pdf" else source_path
    audio_path = directory / f"input-audio{audio_ext}"
    try:
        await _save_upload(image, source_path, settings.max_image_mb * 1024 * 1024, "Question file")
        await _save_upload(audio, audio_path, settings.max_audio_mb * 1024 * 1024, "Audio")
        if image_ext == ".pdf":
            try:
                max_edge = 1600 if options_model.fast_processing else 2160
                render_pdf_page(source_path, image_path, page_number, max_edge=max_edge)
            except InputError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            from PIL import Image, ImageFile

            ImageFile.LOAD_TRUNCATED_IMAGES = False
            with Image.open(image_path) as picture:
                picture.verify()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Image is corrupt or unsupported") from exc
        try:
            media = probe_media(audio_path)
            duration = float(media.get("format", {}).get("duration", 0.0))  # type: ignore[union-attr]
            if duration <= 0:
                raise InputError("Audio duration must be greater than zero")
            if duration > settings.max_audio_seconds:
                raise HTTPException(status_code=413, detail="Audio exceeds the duration limit")
            if not any(stream.get("codec_type") == "audio" for stream in media.get("streams", [])):  # type: ignore[union-attr]
                raise HTTPException(status_code=400, detail="Audio file has no audio stream")
        except InputError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        manager.submit(job_id, directory, image_path, audio_path, options_model)
    except HTTPException:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)
        raise
    except Exception as exc:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)
        logger.exception("Could not queue upload")
        raise HTTPException(status_code=500, detail="Could not queue this video job") from exc
    return JSONResponse({"job_id": job_id}, status_code=202)


@app.get("/jobs/{job_id}")
def get_job(job_id: str, attempt: int = Query(default=0, ge=0, le=120)) -> JSONResponse:
    manager.cleanup_expired()
    status = manager.get(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Job not found")
    status["attempts"] = attempt
    return JSONResponse(status)


def _review_job_directory(job_id: str) -> Path:
    status = manager.get(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if status.get("status") != "running" or status.get("stage") != "reviewing_annotations":
        raise HTTPException(status_code=409, detail="This job is not waiting for annotation review")
    directory = manager.directory_for(job_id)
    if directory is None or not directory.is_dir():
        raise HTTPException(status_code=404, detail="Job files are no longer available")
    return directory


@app.get("/jobs/{job_id}/annotations")
def get_annotations(job_id: str) -> JSONResponse:
    directory = _review_job_directory(job_id)
    try:
        plan = Plan.model_validate_json((directory / "plan.json").read_text(encoding="utf-8"))
        transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
        tokens = json.loads((directory / "ocr.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        logger.exception("Could not load annotation review data for job %s", job_id)
        raise HTTPException(status_code=500, detail="Could not load the annotation review") from exc
    words = [{key: word.get(key) for key in ("i", "text", "start", "end")}
             for word in transcript.get("words", [])]
    readable_tokens = [{"id": token.get("id"), "text": token.get("text")}
                       for token in tokens if token.get("id")]
    return JSONResponse({"plan": plan.model_dump(mode="json"), "words": words,
                         "tokens": readable_tokens})


@app.post("/jobs/{job_id}/annotations")
def save_annotations(job_id: str, plan: Plan) -> JSONResponse:
    directory = _review_job_directory(job_id)
    try:
        transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
        tokens = json.loads((directory / "ocr.json").read_text(encoding="utf-8"))
        validated = semantic_validate(plan, transcript.get("words", []), tokens)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Could not save these annotations") from exc
    except PlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    destination = directory / "approved-plan.json"
    temporary = directory / f"approved-plan-{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(validated.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(destination)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise HTTPException(status_code=507, detail="Could not save these annotations") from exc
    return JSONResponse({"status": "accepted"})


@app.post("/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str) -> JSONResponse:
    if manager.get(job_id) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if not manager.cancel(job_id):
        raise HTTPException(status_code=409, detail="Job is no longer queued or running")
    return JSONResponse({"job_id": job_id, "status": "cancelling"}, status_code=202)


def _completed_file(job_id: str, filename: str, media_type: str, *, download: bool = True) -> FileResponse:
    status = manager.get(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if status.get("status") != "done":
        raise HTTPException(status_code=409, detail="Job is not complete")
    directory = manager.directory_for(job_id)
    path = directory / filename if directory else None
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="Requested output is unavailable")
    return FileResponse(path, media_type=media_type, filename=filename if download else None)


@app.get("/jobs/{job_id}/result")
def get_result(job_id: str) -> FileResponse:
    return _completed_file(job_id, "result.mp4", "video/mp4")


@app.get("/jobs/{job_id}/preview")
def preview_result(job_id: str) -> FileResponse:
    return _completed_file(job_id, "result.mp4", "video/mp4", download=False)


@app.get("/jobs/{job_id}/layer")
def get_layer(job_id: str) -> FileResponse:
    return _completed_file(job_id, "layer.webm", "video/webm")


@app.get("/jobs/{job_id}/debug")
def get_debug(job_id: str) -> FileResponse:
    return _completed_file(job_id, "debug.zip", "application/zip")


@app.get("/health")
def health() -> JSONResponse:
    def has_language() -> bool:
        executable = shutil.which("tesseract")
        if not executable:
            return False
        try:
            result = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=5)
            return result.returncode == 0 and all(lang in result.stdout for lang in ("eng", "hin"))
        except (OSError, subprocess.TimeoutExpired):
            return False

    checks = {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "tesseract": shutil.which("tesseract") is not None,
        "tesseract_eng_hin": has_language(),
        "pdf_support": shutil.which("pdfinfo") is not None and shutil.which("pdftoppm") is not None,
        "whisperx_import": importlib.util.find_spec("whisperx") is not None,
        "whisper_model_configured": bool(settings.whisper_model),
    }
    required = all(checks[key] for key in (
        "ffmpeg", "ffprobe", "tesseract", "tesseract_eng_hin", "pdf_support",
        "whisperx_import", "whisper_model_configured",
    ))
    return JSONResponse({"status": "ok" if required else "degraded", "checks": checks})
