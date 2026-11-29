#!/usr/bin/env python3
"""Render a dependency-light synthetic stroke and markup preview to PNG."""

import argparse
import math
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))

from app.ink.layout import Stroke, layout_markup  # noqa: E402

WIDTH, HEIGHT = 1280, 720


def _pixel(canvas: bytearray, x: int, y: int, color: tuple[int, int, int], alpha: float = 1.0) -> None:
    if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
        return
    index = (y * WIDTH + x) * 3
    a = min(max(alpha, 0.0), 1.0)
    for channel in range(3):
        canvas[index + channel] = round(canvas[index + channel] * (1 - a) + color[channel] * a)


def draw_path(canvas: bytearray, points: list[tuple[float, float]], color: tuple[int, int, int], width: int = 3, alpha: float = 1.0) -> None:
    radius = max(0, width // 2)
    for start, end in zip(points, points[1:]):
        x0, y0 = round(start[0]), round(start[1])
        x1, y1 = round(end[0]), round(end[1])
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        error = dx - dy
        while True:
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    if ox * ox + oy * oy <= radius * radius + 1:
                        _pixel(canvas, x0 + ox, y0 + oy, color, alpha)
            if x0 == x1 and y0 == y1:
                break
            double = 2 * error
            if double > -dy:
                error -= dy
                x0 += sx
            if double < dx:
                error += dx
                y0 += sy


def draw_text(canvas: bytearray, text: str, baseline: int, *, color: tuple[int, int, int] = (27, 27, 31), em: float = 44,
              region: list[int] | None = None, grid: list[int] | None = None,
              keepouts: list[list[int]] | None = None) -> list[Stroke]:
    region = region or [64, 155, 1210, 660]
    grid = grid or [baseline, baseline + 90, baseline + 180, baseline + 270, baseline + 360]
    line_height = max(14, grid[1] - grid[0]) if len(grid) > 1 else max(14, (region[3] - region[1]) * 0.07)
    scale = em / (line_height * 0.67)
    strokes = layout_markup(text, region, grid, keepouts or [], scale=scale, item_id="preview")
    for stroke in strokes:
        draw_path(canvas, stroke.points, color, width=max(2, round(em * .027)))
    return strokes


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def save_png(path: Path, canvas: bytearray) -> None:
    raw = b"".join(b"\x00" + canvas[y * WIDTH * 3:(y + 1) * WIDTH * 3] for y in range(HEIGHT))
    payload = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(raw, 9))
               + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def make_preview(path: Path) -> None:
    canvas = bytearray([255] * (WIDTH * HEIGHT * 3))
    draw_text(canvas, "Question: distance = 12 m, time = 3 s", 92, em=24,
              region=[64, 18, 1210, 130], grid=[92, 130], keepouts=[])
    red, black, yellow = (229, 57, 53), (27, 27, 31), (255, 221, 87)
    # Given values and a key term on the synthetic question line.
    for box in ([420, 94, 505, 106], [650, 94, 710, 106]):
        points = [(box[0] + i * (box[2] - box[0]) / 80, 120 + 7 * math.sin(i * .32)) for i in range(81)]
        draw_path(canvas, points, red, width=3)
    draw_path(canvas, [(240, 110), (390, 113)], black, width=2)

    draw_text(canvas, "v = frac(d,t)", 210, grid=[210, 330], em=44)
    draw_text(canvas, "⇒ v = frac(12,3)", 340, grid=[340, 460], em=44)
    draw_text(canvas, "⇒ v = 4 m/s", 470, grid=[470, 590], em=44)
    # Mini-markup and mark samples: underline, circle, box, arrow, tick, highlight.
    draw_path(canvas, [(90, 495), (360, 497)], black, width=3)
    ellipse = [(1030 + 50 * math.cos(i * .08), 433 + 27 * math.sin(i * .08)) for i in range(81)]
    draw_path(canvas, ellipse, black, width=3)
    draw_path(canvas, [(50, 420), (515, 420), (515, 490), (50, 490), (50, 420)], black, width=3)
    draw_path(canvas, [(590, 432), (555, 455), (530, 455)], black, width=3)
    draw_path(canvas, [(546, 443), (530, 455), (546, 467)], black, width=3)
    draw_path(canvas, [(980, 595), (1004, 615), (1058, 560)], black, width=4)
    draw_path(canvas, [(83, 630), (495, 630)], yellow, width=15, alpha=.55)
    save_png(path, canvas)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/static-preview.png"))
    args = parser.parse_args()
    make_preview(args.out)
    sys.stdout.write(f"{args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
