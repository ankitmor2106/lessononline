"""Persistent Skia-backed ink canvas and partial-stroke helpers."""

import math
from typing import Any

import skia

from app.ink.layout import Stroke


class InkCanvas:
    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.buffer = bytearray(width * height * 4)
        info = skia.ImageInfo.Make(width, height, skia.ColorType.kRGBA_8888_ColorType,
                                   skia.AlphaType.kPremul_AlphaType)
        surface = skia.Surface.MakeRasterDirect(info, self.buffer, width * 4)
        if surface is None:
            raise RuntimeError("Skia could not create the ink surface")
        self.surface = surface
        self.canvas = self.surface.getCanvas()
        self.canvas.clear(skia.ColorTRANSPARENT)

    def draw_path(self, points: list[list[float]] | list[tuple[float, float]], color: str,
                  width: float, alpha: float = 1.0) -> None:
        if len(points) < 2:
            return
        path = skia.Path()
        path.moveTo(float(points[0][0]), float(points[0][1]))
        for x, y in points[1:]:
            path.lineTo(float(x), float(y))
        paint = skia.Paint(
            AntiAlias=True,
            Color=skia.ColorSetARGB(round(255 * max(0.0, min(alpha, 1.0))), *_rgb(color)),
            StrokeWidth=max(1.0, width),
            Style=skia.Paint.kStroke_Style,
            StrokeCap=skia.Paint.kRound_Cap,
            StrokeJoin=skia.Paint.kRound_Join,
        )
        self.canvas.drawPath(path, paint)
        self.surface.flushAndSubmit()


def _rgb(color: str) -> tuple[int, int, int]:
    named = {"black": (27, 27, 31), "red": (229, 57, 53), "yellow": (255, 220, 80)}
    if color in named:
        return named[color]
    value = color.lstrip("#")
    if len(value) != 6:
        return named["black"]
    return tuple(int(value[index:index+2], 16) for index in (0, 2, 4))  # type: ignore[return-value]


def slice_polyline(points: list[list[float]], start: float, end: float) -> list[list[float]]:
    """Return only the arc-length section between normalized progress values."""
    if len(points) < 2:
        return points[:]
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    cumulative = [0.0]
    for length in lengths:
        cumulative.append(cumulative[-1] + length)
    total = cumulative[-1]
    if total <= 1e-9:
        return [points[0], points[-1]]

    def at(value: float) -> list[float]:
        target = min(max(value, 0.0), 1.0) * total
        for index, seg_len in enumerate(lengths):
            if cumulative[index + 1] >= target:
                fraction = (target - cumulative[index]) / max(seg_len, 1e-9)
                a, b = points[index], points[index + 1]
                return [a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction]
        return points[-1][:]

    start_distance, end_distance = start * total, end * total
    result = [at(start)]
    for index in range(1, len(points) - 1):
        if start_distance < cumulative[index] < end_distance:
            result.append(points[index][:])
    result.append(at(end))
    return result


def draw_stroke_increment(canvas: InkCanvas, segment: dict[str, Any], start: float, end: float,
                          color: str, base_width: float) -> tuple[int, int, int, int] | None:
    points = segment.get("path", [])
    partial = slice_polyline(points, start, end)
    if len(partial) < 2:
        return None
    width = max(1.0, base_width * float(segment.get("width_factor", 1.0)))
    canvas.draw_path(partial, color, width, float(segment.get("alpha", 1.0)))
    # Include the round caps and the antialiasing fringe at both ends.
    margin = width / 2 + 2
    xs, ys = zip(*partial)
    left = max(0, math.floor(min(xs) - margin))
    top = max(0, math.floor(min(ys) - margin))
    right = min(canvas.width, math.ceil(max(xs) + margin) + 1)
    bottom = min(canvas.height, math.ceil(max(ys) + margin) + 1)
    return (left, top, right, bottom) if left < right and top < bottom else None
