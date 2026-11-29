"""Process-pool job execution, progress polling, and TTL cleanup."""

import json
import logging
import multiprocessing
import shutil
import threading
import time
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.pipeline import run_pipeline

logger = logging.getLogger(__name__)


class JobOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    fps: int = Field(default=30, ge=1, le=60)
    pointer_color: str = "red"
    language: str = "auto"
    handwriting_scale: float = Field(default=1.0, ge=0.5, le=1.5)
    pen_color: str = "black"
    seed: int = Field(default=0, ge=0, le=4_294_967_295)
    show_pointer: bool = True
    max_write_speed: float = Field(default=0.55, gt=0.01, le=5.0)
    export_layer: bool = False
    fast_processing: bool = True
    review_annotations: bool = False

    @field_validator("pointer_color")
    @classmethod
    def pointer_is_known(cls, value: str) -> str:
        if value not in {"red", "black"}:
            raise ValueError("pointer_color must be red or black")
        return value

    @field_validator("language")
    @classmethod
    def language_is_supported(cls, value: str) -> str:
        value = value.strip().lower()
        if value != "auto" and (len(value) not in {2, 3} or not value.isalpha()):
            raise ValueError("language must be auto or a 2-3 letter language code")
        return value

    @field_validator("pen_color")
    @classmethod
    def pen_color_is_safe(cls, value: str) -> str:
        if value not in {"black", "red"} and not (
            len(value) == 7 and value.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in value[1:])
        ):
            raise ValueError("pen_color must be black, red, or a #RRGGBB value")
        return value


class JobManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.records: dict[str, dict[str, Any]] = {}
        self.futures: dict[str, Future[dict[str, Any]]] = {}
        self.lock = threading.RLock()
        self.executor: ProcessPoolExecutor | None = None
        self.stop_event = threading.Event()
        self.sweeper: threading.Thread | None = None

    def start(self) -> None:
        self.settings.job_root.mkdir(parents=True, exist_ok=True)
        self.executor = ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))
        self.stop_event.clear()
        self.sweeper = threading.Thread(target=self._sweep_loop, name="job-ttl-cleaner", daemon=True)
        self.sweeper.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.sweeper:
            self.sweeper.join(timeout=2)
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None

    def submit(self, job_id: str, directory: Path, image_path: Path, audio_path: Path,
               options: JobOptions) -> None:
        if self.executor is None:
            raise RuntimeError("Job manager has not started")
        created = time.time()
        record = {"job_id": job_id, "status": "queued", "stage": "queued", "progress": 0.0,
                  "created_at": created, "directory": str(directory), "error": None,
                  "warnings": [], "export_layer": options.export_layer}
        with self.lock:
            self.records[job_id] = record
        status_path = directory / "status.json"
        status_path.write_text(json.dumps({key: record[key] for key in ("job_id", "status", "stage", "progress")}), encoding="utf-8")
        future = self.executor.submit(
            run_pipeline, job_id, str(image_path), str(audio_path), str(directory),
            self.settings.model_dump(mode="python"), options.model_dump(mode="python"),
        )
        with self.lock:
            self.futures[job_id] = future
        threading.Thread(target=self._watch, args=(job_id, future), name=f"job-watch-{job_id[:8]}", daemon=True).start()

    def _watch(self, job_id: str, future: Future[dict[str, Any]]) -> None:
        try:
            report = future.result()
            with self.lock:
                record = self.records.get(job_id)
                if record:
                    record.update({"status": "done", "stage": "done", "progress": 1.0, "warnings": report.get("warnings", [])})
        except BaseException as exc:
            logger.exception("Job %s failed", job_id)
            with self.lock:
                record = self.records.get(job_id)
                if record:
                    cancelled = (Path(record["directory"]) / "cancel.flag").exists()
                    record.update({"status": "failed", "stage": "failed", "progress": 1.0,
                                   "error": "Job was cancelled" if cancelled else _public_error(exc)})
                    directory = Path(record["directory"])
                    shutil.rmtree(directory, ignore_errors=True)
                self.futures.pop(job_id, None)
        else:
            with self.lock:
                self.futures.pop(job_id, None)

    def cancel(self, job_id: str) -> bool:
        with self.lock:
            record = self.records.get(job_id)
            if record is None or record.get("status") not in {"queued", "running"}:
                return False
            directory = Path(record["directory"])
            try:
                (directory / "cancel.flag").write_text("cancelled", encoding="utf-8")
            except OSError:
                logger.warning("Could not write cancellation signal for job %s", job_id)
            future = self.futures.get(job_id)
            if future:
                future.cancel()
            return True

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            record = self.records.get(job_id)
            if record is None:
                return None
            result = dict(record)
        status_path = Path(result["directory"]) / "status.json"
        if result["status"] in {"queued", "running"} and status_path.exists():
            try:
                child_status = json.loads(status_path.read_text(encoding="utf-8"))
                result.update(child_status)
                with self.lock:
                    if job_id in self.records:
                        self.records[job_id].update(child_status)
            except (OSError, json.JSONDecodeError):
                logger.warning("Could not read progress state for job %s", job_id)
        result.pop("directory", None)
        result.pop("created_at", None)
        return result

    def directory_for(self, job_id: str) -> Path | None:
        with self.lock:
            record = self.records.get(job_id)
            return Path(record["directory"]) if record else None

    def _sweep_loop(self) -> None:
        while not self.stop_event.wait(3600):
            self.cleanup_expired()

    def cleanup_expired(self) -> None:
        cutoff = time.time() - self.settings.job_ttl_hours * 3600
        with self.lock:
            expired = [job_id for job_id, record in self.records.items()
                       if float(record["created_at"]) < cutoff]
            for job_id in expired:
                record = self.records.pop(job_id)
                shutil.rmtree(record["directory"], ignore_errors=True)


def _public_error(exc: BaseException) -> str:
    from app.utils.errors import AnnotatorError

    if isinstance(exc, AnnotatorError):
        return str(exc)
    # Do not expose model internals, local paths, or subprocess arguments.
    return "The video job failed unexpectedly. Check worker logs for details."
