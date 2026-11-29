"""Eased travel and low-frequency idle pointer motion."""

import math
from typing import Any

import numpy as np


def min_jerk(value: float) -> float:
    t = min(max(value, 0.0), 1.0)
    return 10 * t**3 - 15 * t**4 + 6 * t**5


def travel_path(start: tuple[float, float], end: tuple[float, float], count: int = 24) -> list[list[float]]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = math.hypot(dx, dy)
    arc = min(distance * 0.035, 18.0)
    normal = (-dy / distance, dx / distance) if distance else (0.0, 0.0)
    points = []
    for index in range(count):
        t = index / max(count - 1, 1)
        eased = min_jerk(t)
        bow = math.sin(math.pi * t) * arc
        points.append([start[0] + dx * eased + normal[0] * bow, start[1] + dy * eased + normal[1] * bow])
    return points


def idle_path(
    start: tuple[float, float], end: tuple[float, float], t0: float, t1: float,
    width: int, height: int, seed: int, target: tuple[float, float] | None = None,
) -> list[list[float]]:
    duration = max(0.0, t1 - t0)
    count = max(2, int(math.ceil(duration * 12)) + 1)
    rng = np.random.default_rng(seed)
    phase = float(rng.uniform(0, 2 * math.pi))
    radius = width * 0.0025
    center = target or end
    points = []
    for index in range(count):
        t = index / (count - 1)
        x = start[0] + (end[0] - start[0]) * t
        y = start[1] + (end[1] - start[1]) * t
        fade = math.sin(math.pi * t) if target else 1.0
        time = t0 + duration * t
        x += radius * fade * math.sin(time * math.pi * 1.15 + phase)
        y += radius * fade * 0.7 * math.cos(time * math.pi * 0.85 + phase)
        if target:
            blend = min_jerk(t)
            x += (center[0] - x) * blend
            y += (center[1] - y) * blend
        points.append([min(max(x, 0.0), width - 1.0), min(max(y, 0.0), height - 1.0)])
    return points


def interpolate_path(path: list[list[float]], progress: float) -> tuple[float, float]:
    if not path:
        return (0.0, 0.0)
    if len(path) == 1:
        return (path[0][0], path[0][1])
    value = min(max(progress, 0.0), 1.0) * (len(path) - 1)
    index = min(int(value), len(path) - 2)
    fraction = value - index
    eased = min_jerk(fraction)
    return (
        path[index][0] + (path[index + 1][0] - path[index][0]) * eased,
        path[index][1] + (path[index + 1][1] - path[index][1]) * eased,
    )
