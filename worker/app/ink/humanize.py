"""Seeded stroke smoothing, jitter, and arc-length resampling."""

import math

import numpy as np

from app.ink.layout import Stroke


def _catmull(points: list[tuple[float, float]], samples_per_segment: int = 5) -> list[tuple[float, float]]:
    if len(points) < 3:
        return points[:]
    extended = [points[0], *points, points[-1]]
    result: list[tuple[float, float]] = []
    for i in range(1, len(extended) - 2):
        p0, p1, p2, p3 = extended[i - 1:i + 3]
        for step in range(samples_per_segment):
            t = step / samples_per_segment
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2*p0[0]-5*p1[0]+4*p2[0]-p3[0])*t2 + (-p0[0]+3*p1[0]-3*p2[0]+p3[0])*t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2*p0[1]-5*p1[1]+4*p2[1]-p3[1])*t2 + (-p0[1]+3*p1[1]-3*p2[1]+p3[1])*t3)
            result.append((x, y))
    result.append(points[-1])
    return result


def resample(points: list[tuple[float, float]], spacing: float = 2.0) -> list[tuple[float, float]]:
    if len(points) < 2:
        return points[:]
    distances = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:])]
    cumulative = [0.0]
    for distance in distances:
        cumulative.append(cumulative[-1] + distance)
    total = cumulative[-1]
    if total <= 1e-9:
        return [points[0], points[-1]]
    count = max(2, int(math.ceil(total / max(spacing, 0.1))) + 1)
    result: list[tuple[float, float]] = []
    segment = 0
    for index in range(count):
        target = total * index / (count - 1)
        while segment < len(distances) - 1 and cumulative[segment + 1] < target:
            segment += 1
        span = max(distances[segment], 1e-9)
        fraction = (target - cumulative[segment]) / span
        a, b = points[segment], points[segment + 1]
        result.append((a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction))
    return result


def humanize_strokes(
    strokes: list[Stroke], *, seed: int, canvas_width: int, em: float | None = None
) -> list[Stroke]:
    """Return reproducible strokes with gentle slant, baseline wobble, and jitter."""
    rng = np.random.default_rng(seed)
    em = em or max(18.0, canvas_width * 0.035)
    slant = float(rng.uniform(-0.052, 0.052))
    out: list[Stroke] = []
    for source in strokes:
        smooth = _catmull(source.points)
        sampled = resample(smooth, spacing=max(1.0, em * 0.055))
        jittered: list[tuple[float, float]] = []
        size = float(rng.uniform(0.96, 1.04))
        wobble_phase = float(rng.uniform(0.0, 2 * math.pi))
        wobble_amplitude = float(rng.uniform(-0.03, 0.03)) * em
        center_x = sum(point[0] for point in sampled) / max(len(sampled), 1)
        center_y = sum(point[1] for point in sampled) / max(len(sampled), 1)
        span_x = max(sampled[-1][0] - sampled[0][0], em * 0.1) if sampled else em
        for i, (x, y) in enumerate(sampled):
            taper = 0.35 if i in {0, len(sampled) - 1} else 1.0
            dx = float(rng.normal(0.0, em * 0.0025 * taper))
            dy = float(rng.normal(0.0, em * 0.004 * taper))
            wobble = wobble_amplitude * math.sin((x - sampled[0][0]) / span_x * 2 * math.pi + wobble_phase)
            jittered.append((center_x + (x - center_x) * size + slant * (y - sampled[0][1]) + dx,
                             center_y + (y - center_y) * size + wobble + dy))
        if len(jittered) >= 2:
            dx = jittered[-1][0] - jittered[-2][0]
            dy = jittered[-1][1] - jittered[-2][1]
            length = max(math.hypot(dx, dy), 1e-9)
            jittered[-1] = (jittered[-1][0] + dx / length * em * 0.004,
                            jittered[-1][1] + dy / length * em * 0.004)
            out.append(Stroke(jittered, source.pen_down, source.item_id, source.width_factor, source.alpha))
    return out


def clamp_strokes(strokes: list[Stroke], width: int, height: int) -> list[Stroke]:
    result: list[Stroke] = []
    for stroke in strokes:
        points = [(float(min(max(x, 0.0), width - 1.0)), float(min(max(y, 0.0), height - 1.0)))
                  for x, y in stroke.points]
        if all(math.isfinite(x) and math.isfinite(y) for x, y in points) and len(points) >= 2:
            result.append(Stroke(points, stroke.pen_down, stroke.item_id, stroke.width_factor, stroke.alpha))
    return result
