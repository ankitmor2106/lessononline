"""Writable-region estimation and OCR keep-out generation."""

import json
from pathlib import Path
from statistics import median
from typing import Any

from PIL import Image, ImageDraw


def analyze_space(
    tokens: list[dict[str, Any]], width: int, height: int, handwriting_scale: float = 1.0
) -> dict[str, Any]:
    margin = max(8, round(min(width, height) * 0.02))
    if tokens:
        left = min(int(t["x"]) for t in tokens)
        top = min(int(t["y"]) for t in tokens)
        right = max(int(t["x"]) + int(t["w"]) for t in tokens)
        bottom = max(int(t["y"]) + int(t["h"]) for t in tokens)
        median_height = median(max(1, int(t["h"])) for t in tokens)
    else:
        left, top, right, bottom = margin, margin, width - margin, height // 3
        median_height = max(12, height * 0.025)
    question_box = [left, top, right, bottom]
    candidates = [
        [margin, min(height - margin, bottom + margin), width - margin, height - margin],
        [min(width - margin, right + margin), margin, width - margin, height - margin],
    ]
    candidates = [rect for rect in candidates if rect[2] > rect[0] and rect[3] > rect[1]]
    regions = sorted(candidates, key=lambda rect: (rect[2] - rect[0]) * (rect[3] - rect[1]), reverse=True)
    primary = regions[0] if regions else [margin, margin, width - margin, height - margin]
    line_height = max(12, round(median_height * 1.5 * 1.15 * handwriting_scale))
    baseline = primary[1] + line_height
    grid = []
    while baseline < primary[3] - margin / 2:
        grid.append(round(baseline))
        baseline += line_height
    keepouts = []
    for token in tokens:
        pad = max(3, round(int(token["h"]) * 0.25))
        keepouts.append([
            max(0, int(token["x"]) - pad), max(0, int(token["y"]) - pad),
            min(width, int(token["x"]) + int(token["w"]) + pad),
            min(height, int(token["y"]) + int(token["h"]) + pad),
        ])
    return {
        "canvas": {"width": width, "height": height}, "question_box": question_box,
        "writable_regions": regions, "primary_region": primary, "line_height": line_height,
        "line_grid": grid, "left_margin": max(primary[0], left + round(margin * 0.25)),
        "keepout_boxes": keepouts, "handwriting_scale": handwriting_scale,
    }


def save_space_artifacts(space: dict[str, Any], image_path: Path, tokens: list[dict[str, Any]], out_json: Path, overlay_path: Path) -> None:
    out_json.write_text(json.dumps(space, ensure_ascii=False, indent=2), encoding="utf-8")
    with Image.open(image_path) as source:
        overlay = source.convert("RGB")
    draw = ImageDraw.Draw(overlay)
    for box in space["writable_regions"]:
        draw.rectangle(box, outline=(30, 180, 60), width=3)
    for token in tokens:
        draw.rectangle(
            [token["x"], token["y"], token["x"] + token["w"], token["y"] + token["h"]],
            outline=(220, 40, 40), width=1,
        )
    overlay.save(overlay_path)
