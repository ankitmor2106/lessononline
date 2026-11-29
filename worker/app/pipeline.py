"""End-to-end deterministic orchestration for one annotation video job."""

import json
import logging
import math
import time
import zipfile
import warnings as py_warnings
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from app.audio.transcribe import make_asr_wav, transcribe, write_transcript
from app.config import Settings
from app.ink.humanize import clamp_strokes, humanize_strokes
from app.ink.glyphs import HersheyGlyphs
from app.ink.layout import Stroke, layout_markup
from app.ink.marks import draw_mark
from app.planner.planner import plan_annotations, semantic_validate
from app.planner.resolver import resolve_targets
from app.planner.schema import Plan, Write
from app.render.video import render_video
from app.timing.scheduler import schedule
from app.timing.scheduler import pen_state
from app.utils.errors import InputError, JobCancelledError, RenderError
from app.utils.ffprobe import probe_media
from app.utils.logging import job_context, stage_context
from app.utils.video_verify import verify_visuals
from app.vision.layout_space import analyze_space, save_space_artifacts
from app.vision.ocr import extract_tokens

logger = logging.getLogger(__name__)


def _json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _normalize_image(source: Path, destination: Path, max_edge: int = 2160) -> dict[str, Any]:
    try:
        with py_warnings.catch_warnings():
            py_warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as opened:
                opened.load()
                original_size = opened.size
                image = ImageOps.exif_transpose(opened).copy()
                if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    image = Image.alpha_composite(white, rgba).convert("RGB")
                else:
                    image = image.convert("RGB")
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InputError("The uploaded image is corrupt or too large to decode") from exc
    width, height = image.size
    scale = min(1.0, max_edge / max(width, height))
    new_width = max(2, int(round(width * scale)))
    new_height = max(2, int(round(height * scale)))
    new_width -= new_width % 2
    new_height -= new_height % 2
    if (new_width, new_height) != image.size:
        image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    image.save(destination, format="PNG", compress_level=1 if max_edge <= 1600 else 6)
    return {
        "original_size": list(original_size), "oriented_size": [width, height],
        "size": [new_width, new_height], "scale_factor": new_width / max(width, 1),
        "max_edge": max_edge,
    }


def _probe_audio(path: Path, max_audio_seconds: float) -> float:
    data = probe_media(path)
    streams = data.get("streams", [])
    if not any(stream.get("codec_type") == "audio" for stream in streams):  # type: ignore[union-attr]
        raise InputError("The uploaded file has no audio stream")
    duration = float(data.get("format", {}).get("duration", 0.0))  # type: ignore[union-attr]
    if duration <= 0:
        raise InputError("Audio duration must be greater than zero")
    if duration > max_audio_seconds:
        raise InputError(f"Audio exceeds the {max_audio_seconds / 60:g} minute limit")
    return duration


def _plan_json(plan: Plan, path: Path) -> None:
    path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")


def _write_strokes(path: Path, strokes_by_item: dict[str, list[Stroke]]) -> None:
    payload: dict[str, list[dict[str, Any]]] = {}
    for item_id, strokes in strokes_by_item.items():
        payload[item_id] = [
            {"points": [[round(x, 3), round(y, 3)] for x, y in stroke.points],
             "pen_down": stroke.pen_down, "length": round(stroke.length, 3),
             "bbox": [round(value, 3) for value in stroke.bbox],
             "width_factor": stroke.width_factor, "alpha": stroke.alpha}
            for stroke in strokes
        ]
    _json(path, payload)


def _zip_debug(job_dir: Path) -> None:
    with zipfile.ZipFile(job_dir / "debug.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("transcript.json", "ocr.json", "space.json", "plan.json", "resolved.json", "report.json", "overlay.png"):
            path = job_dir / name
            if path.exists():
                archive.write(path, arcname=name)


def run_pipeline(
    job_id: str,
    image_file: str,
    audio_file: str,
    job_dir: str,
    settings_data: dict[str, Any],
    options: dict[str, Any],
) -> dict[str, Any]:
    """Run the whole job inside a process-pool worker and return a compact report."""
    settings = Settings.model_validate(settings_data)
    directory = Path(job_dir)
    image_path, audio_path = Path(image_file), Path(audio_file)
    status_file = directory / "status.json"
    cancel_file = directory / "cancel.flag"
    warnings: list[str] = []
    timings: dict[str, float] = {}
    job_context.set(job_id)

    def progress(stage: str, value: float) -> None:
        _json(status_file, {"job_id": job_id, "status": "running", "stage": stage, "progress": value})

    def stage(name: str, start_value: float) -> float:
        if cancel_file.exists():
            raise JobCancelledError("Job was cancelled")
        stage_context.set(name)
        progress(name, start_value)
        return time.perf_counter()

    def record(name: str, start_time: float) -> None:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        timings[name] = elapsed_ms / 1000
        logger.info("Pipeline stage complete", extra={"duration_ms": elapsed_ms})

    started = stage("normalizing", 0.02)
    normalized_image = directory / "background.png"
    max_edge = 1600 if options.get("fast_processing", True) else 2160
    image_info = _normalize_image(image_path, normalized_image, max_edge=max_edge)
    audio_duration = _probe_audio(audio_path, settings.max_audio_seconds)
    _json(directory / "input.json", {**image_info, "audio_duration": audio_duration})
    record("normalize", started)

    started = stage("transcribing", 0.12)
    wav_path = directory / "asr.wav"
    converted_duration = make_asr_wav(audio_path, wav_path, settings.ffmpeg_timeout_seconds)
    transcript = transcribe(
        wav_path, min(audio_duration, converted_duration), model_name=settings.whisper_model,
        device=settings.whisper_device, compute_type=settings.whisper_compute_type,
        language=options.get("language") if options.get("language") not in {None, "auto"} else settings.whisper_language,
    )
    write_transcript(directory / "transcript.json", transcript)
    warnings.extend(transcript.get("warnings", []))
    record("transcribe", started)

    started = stage("analyzing_question", 0.25)
    width, height = image_info["size"]
    tokens = extract_tokens(normalized_image, settings.tesseract_lang)
    if not tokens:
        warnings.append("OCR found no question text")
    _json(directory / "ocr.json", tokens)
    space = analyze_space(tokens, width, height, float(options.get("handwriting_scale", 1.0)))
    save_space_artifacts(space, normalized_image, tokens, directory / "space.json", directory / "overlay.png")
    record("ocr_space", started)

    started = stage("planning", 0.36)
    selected_language = options.get("language")
    if selected_language in {None, "auto"}:
        selected_language = transcript.get("language", "unknown")
    plan = plan_annotations(transcript["words"], tokens, space, str(selected_language))
    _plan_json(plan, directory / "plan.json")
    record("planning", started)

    if options.get("review_annotations", False):
        progress("reviewing_annotations", 0.42)
        approval_path = directory / "approved-plan.json"
        review_deadline = time.monotonic() + 600
        while not approval_path.exists() and time.monotonic() < review_deadline:
            if cancel_file.exists():
                raise JobCancelledError("Job was cancelled")
            time.sleep(0.25)
        if approval_path.exists():
            approved_plan = Plan.model_validate_json(approval_path.read_text(encoding="utf-8"))
            plan = semantic_validate(approved_plan, transcript["words"], tokens)
        else:
            warnings.append("Annotation review timed out; the original annotations were used.")
        _plan_json(plan, directory / "plan.json")
    warnings.extend(plan.warnings)

    started_layout = stage("inking", 0.48)
    region = list(space["primary_region"])
    region[0] = max(int(region[0]), int(space["left_margin"]))
    line_grid = list(space["line_grid"])
    keepouts = list(space["keepout_boxes"])
    all_strokes: dict[str, list[Stroke]] = {}
    item_colors: dict[str, str] = {}
    item_boxes: dict[str, list[int]] = {}
    seed = int(options.get("seed", 0))
    glyphs = HersheyGlyphs(settings.glyph_json)
    next_line = 0
    for index, item in enumerate(plan.items):
        if not isinstance(item, Write):
            continue
        line_hint = item.line_hint if item.line_hint is not None else next_line
        line_count = 1 + item.text.count(r"\n")
        next_line = max(next_line, line_hint + line_count)
        display_text = f"=> {item.text}" if item.connector_from else item.text
        strokes = layout_markup(
            display_text, region, line_grid, keepouts,
            scale=float(options.get("handwriting_scale", 1.0)), line_hint=line_hint,
            indent=item.indent or 0.0, item_id=item.id,
            provider=glyphs,
        )
        strokes = clamp_strokes(humanize_strokes(strokes, seed=seed + index, canvas_width=width), width, height)
        overlaps_question = any(
            box[0] - 4 <= x <= box[2] + 4 and box[1] - 4 <= y <= box[3] + 4
            for stroke in strokes for x, y in stroke.points for box in keepouts
        )
        if overlaps_question:
            warnings.append(f"Write item {item.id} was dropped because humanized strokes touched question text")
            continue
        if not strokes:
            warnings.append(f"Write item {item.id} did not fit the writable region")
            continue
        all_strokes[item.id] = strokes
        item_colors[item.id] = item.color or str(options.get("pen_color", "black"))
        bbox = [min(s.bbox[0] for s in strokes), min(s.bbox[1] for s in strokes),
                max(s.bbox[2] for s in strokes), max(s.bbox[3] for s in strokes)]
        item_boxes[item.id] = [round(v) for v in bbox]
    resolved = resolve_targets(plan, tokens, write_boxes=item_boxes)
    warnings.extend(resolved.get("warnings", []))
    _json(directory / "resolved.json", resolved)
    for index, item in enumerate(resolved["items"]):
        if item.get("type") != "mark" or not isinstance(item.get("box"), list):
            continue
        strokes = draw_mark(
            str(item.get("kind")), item["box"], color=str(item.get("color", "black")),
            seed=seed + 1000 + index, item_id=str(item.get("id", "")),
            arrow_to_box=item.get("arrow_to_box"),
        )
        strokes = clamp_strokes(humanize_strokes(strokes, seed=seed + 2000 + index, canvas_width=width), width, height)
        if strokes:
            all_strokes[str(item["id"])] = strokes
            item_colors[str(item["id"])] = str(item.get("color", "black"))
    _write_strokes(directory / "strokes.json", all_strokes)
    record("layout", started_layout)

    started = stage("scheduling", 0.56)
    duration = audio_duration
    timeline = schedule(
        resolved["items"], transcript["words"], all_strokes,
        width=width, height=height, duration=duration,
        seed=seed, max_write_speed=float(options.get("max_write_speed", settings.max_write_speed)),
    )
    warnings.extend(timeline["warnings"])
    _json(directory / "pen_timeline.json", timeline)
    record("schedule", started)

    started = stage("rendering", 0.66)
    fps = int(options.get("fps", settings.fps))
    result_path, layer_path = directory / "result.mp4", directory / "layer.webm"
    render_info = render_video(
        normalized_image, audio_path, timeline, result_path, fps=fps,
        pointer_color=str(options.get("pointer_color", "red")),
        show_pointer=bool(options.get("show_pointer", True)), item_colors=item_colors,
        export_layer=bool(options.get("export_layer", False)), layer_path=layer_path,
        fast_processing=bool(options.get("fast_processing", True)),
        timeout=settings.ffmpeg_timeout_seconds, cancel_file=cancel_file,
    )
    record("render", started)

    started = stage("verifying", 0.94)
    result_probe = probe_media(result_path, timeout=30)
    final_duration = float(result_probe.get("format", {}).get("duration", 0.0))  # type: ignore[union-attr]
    result_streams = result_probe.get("streams", [])
    has_video = any(stream.get("codec_type") == "video" for stream in result_streams)  # type: ignore[union-attr]
    has_audio = any(stream.get("codec_type") == "audio" for stream in result_streams)  # type: ignore[union-attr]
    output_audio_duration = next(
        (float(stream.get("duration", final_duration)) for stream in result_streams  # type: ignore[union-attr]
         if stream.get("codec_type") == "audio"),
        0.0,
    )
    duration_delta = abs(final_duration - audio_duration)
    segment_checks = timeline["segments"]
    contiguous = bool(segment_checks) and abs(float(segment_checks[0]["t0"])) <= 1e-8 and abs(float(segment_checks[-1]["t1"]) - duration) <= 1e-8
    contiguous = contiguous and all(abs(float(left["t1"]) - float(right["t0"])) <= 1e-8
                                    for left, right in zip(segment_checks, segment_checks[1:]))
    write_onsets = []
    for item in resolved["items"]:
        if item.get("type") != "write":
            continue
        starts = [float(segment["t0"]) for segment in segment_checks
                  if segment.get("item_id") == item.get("id") and segment.get("kind") == "write"]
        if starts:
            anchor = min(max(int(item["anchor_start"]), 0), max(0, len(transcript["words"]) - 1))
            anchor_time = float(transcript["words"][anchor]["start"])
            write_onsets.append({"id": item["id"], "start": min(starts), "anchor_start": anchor_time,
                                 "delta_seconds": min(starts) - anchor_time})
    max_pointer_jump = 0.0
    previous_state = pen_state(timeline, 0.0)
    for frame in range(1, render_info["frame_count"]):
        state = pen_state(timeline, frame / fps)
        max_pointer_jump = max(max_pointer_jump, math.dist((previous_state.x, previous_state.y), (state.x, state.y)))
        previous_state = state
    verification = {
        "audio_present": has_audio,
        "video_present": has_video,
        "duration_seconds": final_duration,
        "input_audio_seconds": audio_duration,
        "duration_within_one_frame": duration_delta <= 1 / fps + 0.02,
        "audio_stream_duration": output_audio_duration,
        "audio_stream_matches_video": abs(output_audio_duration - final_duration) <= 1 / fps + 0.02,
        "resolution": render_info["resolution"],
        "resolution_even": render_info["resolution"][0] % 2 == 0 and render_info["resolution"][1] % 2 == 0,
        "layer_exported": render_info["layer_exported"],
        "timeline_contiguous": contiguous,
        "write_onsets": write_onsets,
        "max_pointer_jump_px_per_frame": round(max_pointer_jump, 3),
    }
    try:
        visual_checks = verify_visuals(result_path, normalized_image, tokens, space, resolved)
        verification.update(visual_checks)
    except RenderError as exc:
        verification["visual_checks_error"] = str(exc)
        warnings.append("Visual frame checks could not be completed")
    if not has_video or not has_audio:
        raise InputError("Rendered output is missing a video or audio stream")
    if not verification["duration_within_one_frame"]:
        warnings.append("Output duration differs from source audio by more than one frame")
    if not contiguous:
        warnings.append("Pen timeline is not contiguous")
    if max_pointer_jump > width * 0.08:
        warnings.append("Pointer moved more than 8% of the frame width between frames")
    if verification.get("first_frame_ssim_pass") is False:
        warnings.append("First frame differs from the normalized background (SSIM <= 0.99)")
    if verification.get("writable_region_only") is False:
        warnings.append("Last frame changed pixels outside writable or marked regions")
    if verification.get("question_text_unchanged_except_marks") is False:
        warnings.append("Last frame changed OCR question text outside a resolved mark")
    for onset in write_onsets:
        if abs(float(onset["delta_seconds"])) > 0.25:
            warnings.append(f"Write item {onset['id']} begins outside the 250 ms sync tolerance")
    record("verification", started)
    report = {"job_id": job_id, "status": "done", "verification": verification,
              "warnings": list(dict.fromkeys(warnings)), "stage_seconds": timings,
              "frame_count": render_info["frame_count"], "fps": fps}
    _json(directory / "report.json", report)
    _zip_debug(directory)
    _json(status_file, {"job_id": job_id, "status": "done", "stage": "done", "progress": 1.0,
                        "warnings": report["warnings"]})
    # Keep review artifacts and output; discard the large temporary ASR waveform.
    wav_path.unlink(missing_ok=True)
    return report
