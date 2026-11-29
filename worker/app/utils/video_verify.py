"""Frame-level visual sanity checks for the rendered video."""

import io
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.utils.errors import RenderError


def _frame(path: Path, *, seek_end: bool = False, timeout: int = 30) -> np.ndarray:
    command = ["ffmpeg", "-nostdin", "-v", "error"]
    if seek_end:
        command.extend(["-sseof", "-0.04"])
    command.extend(["-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"])
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RenderError("Could not inspect rendered video frames") from exc
    if result.returncode != 0 or not result.stdout:
        raise RenderError("Rendered video did not contain a decodable frame")
    with Image.open(io.BytesIO(result.stdout)) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _ssim(left: np.ndarray, right: np.ndarray) -> float:
    a, b = left.astype(np.float64), right.astype(np.float64)
    means_a, means_b = a.mean(axis=(0, 1)), b.mean(axis=(0, 1))
    centered_a, centered_b = a - means_a, b - means_b
    variance_a = (centered_a * centered_a).mean(axis=(0, 1))
    variance_b = (centered_b * centered_b).mean(axis=(0, 1))
    covariance = (centered_a * centered_b).mean(axis=(0, 1))
    c1, c2 = 6.5025, 58.5225
    scores = ((2 * means_a * means_b + c1) * (2 * covariance + c2)) / (
        (means_a * means_a + means_b * means_b + c1) * (variance_a + variance_b + c2)
    )
    return float(scores.mean())


def _mask_box(mask: np.ndarray, box: list[float]) -> None:
    height, width = mask.shape
    x0, y0, x1, y1 = [round(value) for value in box]
    x0, x1 = max(0, x0), min(width, x1)
    y0, y1 = max(0, y0), min(height, y1)
    if x1 > x0 and y1 > y0:
        mask[y0:y1, x0:x1] = True


def verify_visuals(
    video_path: Path,
    background_path: Path,
    tokens: list[dict[str, Any]],
    space: dict[str, Any],
    resolved_plan: dict[str, Any],
) -> dict[str, Any]:
    """Check first-frame similarity and keep the last frame's changes in allowed areas."""
    with Image.open(background_path) as image:
        background = np.asarray(image.convert("RGB"), dtype=np.uint8)
    first = _frame(video_path)
    last = _frame(video_path, seek_end=True)
    if first.shape != background.shape or last.shape != background.shape:
        return {"frame_resolution_matches": False, "first_frame_ssim": 0.0,
                "writable_region_only": False, "question_text_unchanged_except_marks": False}
    first_ssim = _ssim(background, first)
    delta = np.max(np.abs(last.astype(np.int16) - background.astype(np.int16)), axis=2)
    changed = delta > 20
    allowed = np.zeros(changed.shape, dtype=bool)
    for region in space.get("writable_regions", []):
        _mask_box(allowed, region)
    marked = np.zeros(changed.shape, dtype=bool)
    for item in resolved_plan.get("items", []):
        if item.get("type") == "mark" and isinstance(item.get("box"), list):
            _mask_box(allowed, item["box"])
            _mask_box(marked, item["box"])
    outside_changes = int(np.count_nonzero(changed & ~allowed))
    question_mask = np.zeros(changed.shape, dtype=bool)
    for token in tokens:
        _mask_box(question_mask, [token["x"], token["y"], token["x"] + token["w"], token["y"] + token["h"]])
    question_changes = int(np.count_nonzero(changed & question_mask & ~marked))
    return {
        "frame_resolution_matches": True,
        "first_frame_ssim": round(first_ssim, 6),
        "first_frame_ssim_pass": first_ssim > 0.99,
        "last_frame_changed_pixels_outside_allowed_regions": outside_changes,
        "writable_region_only": outside_changes == 0,
        "question_text_changed_pixels_except_marks": question_changes,
        "question_text_unchanged_except_marks": question_changes == 0,
    }
