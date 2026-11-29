#!/usr/bin/env python3
"""Run one complete pipeline job without starting the HTTP API."""

import argparse
import logging
import shutil
import uuid
from pathlib import Path

from app.config import get_settings
from app.jobs import JobOptions
from app.pipeline import run_pipeline
from app.utils.logging import configure_logging


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", default="auto")
    parser.add_argument("--pointer-color", choices=("red", "black"), default="red")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-layer", action="store_true")
    parser.add_argument("--full-resolution", action="store_true",
                        help="keep up to 2160 px page detail instead of the faster 1600 px default")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    job_id = uuid.uuid4().hex
    work = settings.job_root / job_id
    work.mkdir(parents=True, exist_ok=False)
    image = work / f"input-image{args.image.suffix.lower()}"
    audio = work / f"input-audio{args.audio.suffix.lower()}"
    shutil.copy2(args.image, image)
    shutil.copy2(args.audio, audio)
    options = JobOptions(language=args.language, pointer_color=args.pointer_color,
                         seed=args.seed, export_layer=not args.no_layer,
                         fast_processing=not args.full_resolution)
    report = run_pipeline(job_id, str(image), str(audio), str(work),
                          settings.model_dump(mode="python"), options.model_dump(mode="python"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(work / "result.mp4", args.out)
    logging.getLogger(__name__).info("Created %s (%s frames)", args.out, report["frame_count"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
