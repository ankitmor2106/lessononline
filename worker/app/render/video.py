"""Frame streaming, audio muxing, pointer overlay, and optional alpha export."""

import logging
import math
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from app.render.canvas import InkCanvas, draw_stroke_increment
from app.timing.scheduler import pen_state
from app.utils.errors import JobCancelledError, RenderError

logger = logging.getLogger(__name__)


def _pointer(image: Image.Image, x: float, y: float, radius: float, color: str, pen_down: bool) -> None:
    draw = ImageDraw.Draw(image, "RGBA")
    r = radius * (1.18 if pen_down else 1.0)
    cx, cy = round(x), round(y)
    draw.ellipse((cx-r-2, cy-r-2, cx+r+2, cy+r+2), fill=(0, 0, 0, 35))
    fill = (229, 57, 53, 255) if color == "red" else (25, 25, 28, 255)
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill=fill, outline=(255, 255, 255, 245), width=max(1, round(r*0.28)))


def _refresh_ink(frame: Image.Image, background: np.ndarray, overlay: np.ndarray,
                 bounds: tuple[int, int, int, int]) -> None:
    left, top, right, bottom = bounds
    patch = overlay[top:bottom, left:right].astype(np.uint16)
    base = background[top:bottom, left:right].astype(np.uint16)
    rgb = patch[:, :, :3] + (base * (255 - patch[:, :, 3:4]) + 127) // 255
    frame.paste(Image.fromarray(np.minimum(rgb, 255).astype(np.uint8)), (left, top))


def _write_pipe(process: subprocess.Popen[bytes], frames: queue.Queue[bytes | None], errors: list[BaseException]) -> None:
    try:
        if process.stdin is None:
            raise RuntimeError("FFmpeg stdin is unavailable")
        while True:
            frame = frames.get()
            if frame is None:
                break
            process.stdin.write(frame)
        process.stdin.close()
    except BaseException as exc:
        errors.append(exc)
        try:
            if process.stdin:
                process.stdin.close()
        except OSError:
            pass


def _start_ffmpeg(command: list[str]) -> subprocess.Popen[bytes]:
    try:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as exc:
        raise RenderError("FFmpeg could not be started") from exc


def render_video(
    background_path: Path,
    audio_path: Path,
    timeline: dict[str, Any],
    output_mp4: Path,
    *,
    fps: int = 30,
    pointer_color: str = "red",
    show_pointer: bool = True,
    item_colors: dict[str, str] | None = None,
    export_layer: bool = False,
    layer_path: Path | None = None,
    fast_processing: bool = False,
    timeout: int = 900,
    cancel_file: Path | None = None,
) -> dict[str, Any]:
    """Render incremental RGB frames and mux the original narration audio."""
    try:
        with Image.open(background_path) as source:
            background_image = source.convert("RGB")
        background = np.asarray(background_image, dtype=np.uint8)
    except OSError as exc:
        raise RenderError("Could not load the normalized background") from exc
    height, width = background.shape[:2]
    duration = float(timeline["duration"])
    frame_count = math.ceil(duration * fps)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    item_colors = item_colors or {}
    draw_segments = [segment for segment in timeline["segments"] if segment.get("kind") in {"write", "mark"}]
    base_width = max(1.0, width * 0.0027)

    def render_pass(target: Path, transparent: bool) -> None:
        if transparent:
            command = [
                "ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-an", "-t", f"{duration:.6f}",
                "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", str(target),
            ]
        else:
            command = [
                "ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset",
                "superfast" if fast_processing else "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
                "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart", "-t", f"{duration:.6f}", str(target),
            ]
        ink = InkCanvas(width, height)
        overlay_view = np.frombuffer(ink.buffer, dtype=np.uint8).reshape(height, width, 4)
        page = background_image.copy() if not transparent else None
        process = _start_ffmpeg(command)
        deadline = time.monotonic() + timeout
        frames: queue.Queue[bytes | None] = queue.Queue(maxsize=4)
        writer_errors: list[BaseException] = []
        writer = threading.Thread(target=_write_pipe, args=(process, frames, writer_errors), daemon=True)
        writer.start()
        previous = [0.0] * len(draw_segments)
        draw_index = 0
        try:
            def enqueue(frame_bytes: bytes) -> None:
                while True:
                    if writer_errors:
                        raise RenderError("FFmpeg stopped accepting frames") from writer_errors[0]
                    if process.poll() is not None:
                        raise RenderError("FFmpeg exited before frame rendering finished")
                    if time.monotonic() >= deadline:
                        raise RenderError("FFmpeg exceeded the render time limit")
                    try:
                        frames.put(frame_bytes, timeout=0.25)
                        return
                    except queue.Full:
                        continue

            for n in range(frame_count):
                if cancel_file and cancel_file.exists():
                    raise JobCancelledError("Job was cancelled")
                timestamp = n / fps
                while draw_index < len(draw_segments):
                    segment = draw_segments[draw_index]
                    t0, t1 = float(segment["t0"]), float(segment["t1"])
                    if timestamp < t0:
                        break
                    progress = min(1.0, max(0.0, (timestamp - t0) / max(t1 - t0, 1e-9)))
                    if progress > previous[draw_index]:
                        item_id = str(segment.get("item_id", ""))
                        bounds = draw_stroke_increment(ink, segment, previous[draw_index], progress,
                                              item_colors.get(item_id, "black"), base_width)
                        if page is not None and bounds is not None:
                            _refresh_ink(page, background, overlay_view, bounds)
                        previous[draw_index] = progress
                    if timestamp >= t1:
                        draw_index += 1
                    else:
                        break
                state = pen_state(timeline, timestamp)
                if transparent:
                    overlay = overlay_view.copy()
                    alpha = overlay[:, :, 3:4].astype(np.uint16)
                    straight = np.where(
                        alpha > 0,
                        np.minimum(255, overlay[:, :, :3].astype(np.uint16) * 255 // np.maximum(alpha, 1)),
                        0,
                    ).astype(np.uint8)
                    overlay[:, :, :3] = straight
                    frame = Image.fromarray(overlay, mode="RGBA")
                    if show_pointer:
                        _pointer(frame, state.x, state.y, width * 0.0055, pointer_color, state.pen_down)
                    frame_bytes = frame.tobytes()
                else:
                    assert page is not None
                    if show_pointer:
                        radius = width * 0.0055
                        margin = math.ceil(radius * 1.18) + 3
                        x, y = round(state.x), round(state.y)
                        box = (x - margin, y - margin, x + margin + 1, y + margin + 1)
                        under_pointer = page.crop(box)
                        _pointer(page, state.x, state.y, radius, pointer_color, state.pen_down)
                        frame_bytes = page.tobytes()
                        page.paste(under_pointer, box)
                    else:
                        frame_bytes = page.tobytes()
                enqueue(frame_bytes)
            while True:
                try:
                    frames.put(None, timeout=0.25)
                    break
                except queue.Full:
                    if writer_errors or process.poll() is not None or time.monotonic() >= deadline:
                        raise RenderError("FFmpeg stopped before the final frame")
            writer.join(timeout=30)
            if writer.is_alive():
                raise RenderError("FFmpeg frame writer did not finish")
            return_code = process.wait(timeout=max(0.1, deadline - time.monotonic()))
            stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
            if writer_errors or return_code != 0:
                logger.error("FFmpeg render failed: %s", stderr[-3000:])
                raise RenderError("FFmpeg could not encode the video")
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired, RenderError, JobCancelledError) as exc:
            try:
                process.kill()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if isinstance(exc, (RenderError, JobCancelledError)):
                raise
            raise RenderError("Video frame rendering was interrupted") from exc
        finally:
            if process.stderr:
                process.stderr.close()

    render_pass(output_mp4, False)
    if export_layer and layer_path:
        render_pass(layer_path, True)
    return {"frame_count": frame_count, "fps": fps, "duration": duration,
            "resolution": [width, height], "layer_exported": bool(export_layer and layer_path)}
