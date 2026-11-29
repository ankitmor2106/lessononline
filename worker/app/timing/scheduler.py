"""Word-anchor scheduler and deterministic pen timeline."""

import math
from dataclasses import dataclass
from typing import Any

from app.ink.layout import Stroke
from app.timing.pointer import idle_path, interpolate_path, travel_path

LEAD = 0.10
TAIL = 0.20


@dataclass(frozen=True)
class PenState:
    x: float
    y: float
    pen_down: bool
    drawn_stroke_progress: float


def _path_length(points: list[tuple[float, float]]) -> float:
    return sum(math.hypot(b[0]-a[0], b[1]-a[1]) for a, b in zip(points, points[1:]))


def _stroke_path(stroke: Stroke) -> list[list[float]]:
    return [[float(x), float(y)] for x, y in stroke.points]


def schedule(
    items: list[dict[str, Any]],
    words: list[dict[str, Any]],
    strokes_by_item: dict[str, list[Stroke]],
    *,
    width: int,
    height: int,
    duration: float,
    seed: int = 0,
    max_write_speed: float = 0.55,
    travel_speed: float | None = None,
    lead: float = LEAD,
    tail: float = TAIL,
) -> dict[str, Any]:
    """Build contiguous timeline segments that start ink close to each anchor."""
    if duration <= 0:
        raise ValueError("duration must be positive")
    max_speed = max_write_speed * width
    travel_speed = travel_speed or 0.85 * width
    current = (max(0.0, width * 0.04), max(0.0, height * 0.08))
    cursor = 0.0
    segments: list[dict[str, Any]] = []
    warnings: list[str] = []

    def append_segment(kind: str, t0: float, t1: float, path: list[list[float]], **extra: Any) -> None:
        nonlocal cursor, current
        t0 = max(cursor, t0)
        t1 = min(duration, max(t0, t1))
        if t1 <= t0:
            return
        if t0 > cursor + 1e-8:
            gap_path = idle_path(current, current, cursor, t0, width, height, seed + len(segments))
            segments.append({"kind": "idle", "t0": cursor, "t1": t0, "path": gap_path, "pen_down": False})
        segment: dict[str, Any] = {"kind": kind, "t0": t0, "t1": t1, "path": path, "pen_down": kind in {"write", "mark"}}
        segment.update(extra)
        segments.append(segment)
        if path:
            current = (float(path[-1][0]), float(path[-1][1]))
        cursor = t1

    def upcoming_route(index: int) -> tuple[float, tuple[float, float], float, str] | None:
        if index + 1 >= len(items):
            return None
        next_item = items[index + 1]
        next_start = min(max(int(next_item.get("anchor_start", 0)), 0), max(0, len(words) - 1))
        next_window = max(0.0, float(words[next_start].get("start", 0.0)) - lead)
        next_strokes = strokes_by_item.get(str(next_item.get("id", "")), [])
        if next_strokes and next_strokes[0].points:
            point = next_strokes[0].points[0]
            destination = (float(point[0]), float(point[1]))
        elif isinstance(next_item.get("box"), list) and len(next_item["box"]) == 4:
            box = next_item["box"]
            destination = ((float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2)
        else:
            destination = current
        distance = math.dist(current, destination)
        travel_time = max(0.05, distance / max(travel_speed, 1.0)) if distance > 2 else 0.0
        return next_window, destination, travel_time, str(next_item.get("id", ""))

    def preposition(route: tuple[float, tuple[float, float], float, str] | None, seed_offset: int) -> None:
        if route is None:
            return
        next_window, destination, travel_time, next_id = route
        travel_start = max(cursor, next_window - travel_time)
        if travel_start > cursor:
            path = idle_path(current, current, cursor, travel_start, width, height, seed + seed_offset)
            append_segment("hover", cursor, travel_start, path, item_id=next_id)
        if travel_time > 0:
            path = travel_path(current, destination)
            append_segment("travel", cursor, min(duration, cursor + travel_time), path, item_id=next_id)

    for item_index, item in enumerate(items):
        if not words:
            continue
        start_i = min(max(int(item.get("anchor_start", 0)), 0), len(words) - 1)
        end_i = min(max(int(item.get("anchor_end", start_i)), start_i), len(words) - 1)
        window_start = max(0.0, float(words[start_i].get("start", 0.0)) - lead)
        window_end = min(duration, float(words[end_i].get("end", window_start)) + tail)
        strokes = strokes_by_item.get(str(item.get("id", "")), [])
        if strokes and strokes[0].points:
            target = strokes[0].points[0]
        elif item.get("type") == "hover" and isinstance(item.get("box"), list) and len(item["box"]) == 4:
            box = item["box"]
            target = ((float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2)
        else:
            target = current
        target_tuple = (float(target[0]), float(target[1]))
        travel_dist = math.dist(current, target_tuple)
        natural_travel = max(0.05, travel_dist / max(travel_speed, 1.0)) if travel_dist > 2 else 0.0
        travel_start = max(cursor, window_start - natural_travel)
        if travel_start > cursor:
            gap_path = idle_path(current, current, cursor, travel_start, width, height, seed + item_index)
            append_segment("hover", cursor, travel_start, gap_path)
        # Keep pointer speed physically consistent. Compressing a late move to
        # fit before the word anchor makes the pointer jump across the page.
        travel_duration = natural_travel
        arrive = max(cursor + travel_duration, window_start)
        tpath = travel_path(current, target_tuple)
        append_segment("travel", cursor, min(arrive, duration), tpath, item_id=item.get("id"))
        if cursor < window_start:
            hover_path = idle_path(current, current, cursor, window_start, width, height, seed + 17 + item_index)
            append_segment("hover", cursor, window_start, hover_path, item_id=item.get("id"))
        if not strokes:
            route = upcoming_route(item_index)
            end_time = max(cursor, min(window_end, duration))
            if route:
                end_time = min(end_time, max(cursor, route[0] - route[2]))
            if end_time > cursor:
                path = idle_path(current, current, cursor, end_time, width, height, seed + 23 + item_index)
                append_segment("hover", cursor, end_time, path, item_id=item.get("id"))
            preposition(route, 53 + item_index)
            continue
        total_length = sum(max(stroke.length, 1.0) for stroke in strokes)
        stroke_transit = [0.0]
        for previous_stroke, next_stroke in zip(strokes, strokes[1:]):
            distance = math.dist(previous_stroke.points[-1], next_stroke.points[0])
            stroke_transit.append(max(0.018, distance / max(travel_speed, 1.0)))
        transit_total = sum(stroke_transit)
        min_duration = total_length / max(max_speed, 1.0)
        natural_duration = total_length / max(width * 0.19, 1.0)
        available_draw = max(0.0, window_end - cursor)
        draw_duration = max(min_duration, min(max(0.0, available_draw - transit_total), natural_duration))
        if available_draw + 1e-6 < min_duration + transit_total:
            warnings.append(f"Item {item.get('id')} is late; maximum write speed reached")
        pause_total = min(max(0, len(strokes) - 1) * 0.02, max(0.0, draw_duration * 0.08))
        active_duration = max(min_duration, draw_duration - pause_total)
        weights = [max(stroke.length, 1.0) for stroke in strokes]
        weight_sum = sum(weights)
        item_start = cursor
        for stroke_index, stroke in enumerate(strokes):
            if stroke_index > 0:
                start_point = (float(stroke.points[0][0]), float(stroke.points[0][1]))
                transit_path = travel_path(current, start_point)
                transit_duration = stroke_transit[stroke_index]
                append_segment("travel", cursor, min(duration, cursor + transit_duration), transit_path,
                               item_id=item.get("id"))
            segment_duration = active_duration * weights[stroke_index] / max(weight_sum, 1.0)
            path = _stroke_path(stroke)
            append_segment("mark" if item.get("type") == "mark" else "write", cursor,
                           min(duration, cursor + segment_duration), path,
                           item_id=item.get("id"), stroke_ref=f"{item.get('id')}:{stroke_index}",
                           width_factor=stroke.width_factor, alpha=stroke.alpha)
            if stroke_index < len(strokes) - 1 and pause_total > 0 and cursor < duration:
                pause = pause_total / (len(strokes) - 1)
                pause_path = idle_path(current, current, cursor, min(duration, cursor + pause), width, height, seed + 31 + stroke_index)
                append_segment("hover", cursor, min(duration, cursor + pause), pause_path, item_id=item.get("id"))
        # Remaining speech window is filled with continuous hovering at the result.
        natural_end = cursor
        route = upcoming_route(item_index)
        ideal_end = max(item_start + min_duration, window_end)
        if route:
            ideal_end = max(item_start + min_duration, min(window_end, max(natural_end, route[0] - route[2])))
        ideal_end = min(duration, ideal_end)
        if ideal_end > natural_end:
            path = idle_path(current, current, natural_end, ideal_end, width, height, seed + 47 + item_index)
            append_segment("hover", natural_end, ideal_end, path, item_id=item.get("id"))
        preposition(route, 71 + item_index)
    if cursor < duration:
        rest = min(duration, cursor + 0.8)
        if rest > cursor:
            path = idle_path(current, current, cursor, rest, width, height, seed + 101)
            append_segment("idle", cursor, rest, path)
        if cursor < duration:
            path = idle_path(current, current, cursor, duration, width, height, seed + 102)
            append_segment("idle", cursor, duration, path)
    if not segments:
        segments = [{"kind": "idle", "t0": 0.0, "t1": duration,
                     "path": idle_path(current, current, 0.0, duration, width, height, seed), "pen_down": False}]
    return {"duration": duration, "width": width, "height": height, "segments": segments,
            "warnings": warnings, "seed": seed}


def pen_state(timeline: dict[str, Any], t: float) -> PenState:
    """Interpolate a timeline at time t, including partial stroke progress."""
    duration = float(timeline["duration"])
    t = min(max(t, 0.0), duration)
    segments = timeline["segments"]
    low, high = 0, len(segments) - 1
    while low <= high:
        mid = (low + high) // 2
        segment = segments[mid]
        t0, t1 = float(segment["t0"]), float(segment["t1"])
        if t < t0:
            high = mid - 1
            continue
        if t > t1:
            low = mid + 1
            continue
        progress = (t - t0) / max(t1 - t0, 1e-9)
        x, y = interpolate_path(segment.get("path", []), progress)
        pen_down = bool(segment.get("pen_down", False))
        return PenState(x, y, pen_down, progress if pen_down else 0.0)
    last = segments[-1]
    x, y = interpolate_path(last.get("path", []), 1.0)
    return PenState(x, y, False, 0.0)
