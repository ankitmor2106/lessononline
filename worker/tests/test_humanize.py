from app.ink.humanize import humanize_strokes, resample
from app.ink.layout import Stroke


def test_humanization_is_deterministic_and_finite() -> None:
    source = [Stroke([(10, 10), (30, 20), (60, 10)])]
    a = humanize_strokes(source, seed=42, canvas_width=640)
    b = humanize_strokes(source, seed=42, canvas_width=640)
    assert a[0].points == b[0].points
    assert all(abs(x) < 1000 and abs(y) < 1000 for stroke in a for x, y in stroke.points)


def test_resampling_uses_near_uniform_arc_length_steps() -> None:
    points = resample([(0, 0), (3, 4), (10, 4)], spacing=1.0)
    distances = [((b[0]-a[0])**2 + (b[1]-a[1])**2)**.5 for a, b in zip(points, points[1:])]
    assert max(distances) - min(distances) < 1e-6
