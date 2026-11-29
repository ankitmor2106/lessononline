"""Geometric mark paths for OCR targets and written results."""

import math

import numpy as np

from app.ink.layout import Stroke


def draw_mark(
    kind: str,
    box: list[float],
    *,
    color: str = "black",
    seed: int = 0,
    item_id: str = "",
    arrow_to_box: list[float] | None = None,
) -> list[Stroke]:
    x0, y0, x1, y1 = box
    width, height = max(8.0, x1 - x0), max(8.0, y1 - y0)
    pad = max(3.0, height * 0.12)
    rng = np.random.default_rng(seed)
    if kind in {"underline", "wavy"}:
        start_x, end_x = x0 - 0.02 * width, x1 + 0.02 * width
        y = y1 + pad
        count = 80 if kind == "wavy" else 12
        amplitude = max(2.0, height * 0.25) if kind == "wavy" else 0.0
        waves = float(rng.integers(3, 6))
        points = []
        for i in range(count + 1):
            u = i / count
            yy = y + (u - 0.5) * height * 0.025 + amplitude * math.sin(u * waves * 2 * math.pi)
            points.append((start_x + u * (end_x - start_x), yy))
        return [Stroke(points, True, item_id)]
    if kind in {"circle", "box"}:
        if kind == "circle":
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            rx, ry = width * 0.57, height * 0.62
            phase = float(rng.uniform(-0.08, 0.08))
            points = [(cx + rx * math.cos(t + phase), cy + ry * math.sin(t + phase))
                      for t in np.linspace(-math.pi / 2, 3 * math.pi / 2 + 0.16, 96)]
            return [Stroke(points, True, item_id)]
        dx, dy = width * 0.06, height * 0.16
        left, top, right, bottom = x0 - dx, y0 - dy, x1 + dx, y1 + dy
        points = [(left, top), (right, top + height * .015), (right - .01*width, bottom),
                  (left, bottom - height * .01), (left, top)]
        return [Stroke(points, True, item_id)]
    if kind == "arrow":
        if arrow_to_box:
            target_x0, target_y0, target_x1, target_y1 = arrow_to_box
            start = (x1 + pad, (y0 + y1) / 2)
            end = (target_x0 - pad, (target_y0 + target_y1) / 2)
        else:
            start = (x0 - pad, y1 + pad)
            end = (x1 + pad, y0 - pad)
        mid = ((start[0] + end[0]) / 2, min(start[1], end[1]) - max(height, 16.0))
        points = []
        for t in np.linspace(0.0, 1.0, 40):
            omt = 1 - t
            points.append((omt*omt*start[0] + 2*omt*t*mid[0] + t*t*end[0], omt*omt*start[1] + 2*omt*t*mid[1] + t*t*end[1]))
        angle = math.atan2(points[-1][1] - points[-2][1], points[-1][0] - points[-2][0])
        head = []
        for offset in (-0.55, 0.55):
            head.append((end[0] - 14 * math.cos(angle + offset), end[1] - 14 * math.sin(angle + offset)))
        return [Stroke(points, True, item_id), Stroke([head[0], end, head[1]], True, item_id)]
    if kind == "tick":
        return [Stroke([(x0, y0 + height * .55), (x0 + width * .32, y1), (x1, y0)], True, item_id)]
    if kind == "highlight":
        y = (y0 + y1) / 2
        return [Stroke([(x0, y), (x1, y)], True, item_id, width_factor=7.0, alpha=0.34)]
    return []
