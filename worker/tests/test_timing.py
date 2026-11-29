from hypothesis import given, settings as hypothesis_settings, strategies as st

from app.ink.layout import Stroke
from app.timing.scheduler import pen_state, schedule


@hypothesis_settings(max_examples=50, deadline=None)
@given(st.integers(min_value=1, max_value=20), st.floats(min_value=1, max_value=10, allow_nan=False))
def test_timeline_contiguous_and_bounded(word_count: int, duration: float) -> None:
    words = [{"i": i, "text": "x", "start": duration*i/word_count,
              "end": duration*(i+0.5)/word_count} for i in range(word_count)]
    items = [{"id": "w0", "type": "write", "anchor_start": 0, "anchor_end": word_count-1}]
    strokes = {"w0": [Stroke([(10, 10), (80, 10)])]}
    timeline = schedule(items, words, strokes, width=320, height=240, duration=duration, seed=4)
    segments = timeline["segments"]
    assert abs(segments[0]["t0"]) < 1e-8
    assert abs(segments[-1]["t1"] - duration) < 1e-8
    assert all(abs(a["t1"] - b["t0"]) < 1e-8 for a, b in zip(segments, segments[1:]))


def test_ink_onset_tracks_anchor_and_is_seeded() -> None:
    words = [{"i": 0, "text": "velocity", "start": 1.0, "end": 1.5}]
    items = [{"id": "w0", "type": "write", "anchor_start": 0, "anchor_end": 0}]
    strokes = {"w0": [Stroke([(10, 10), (80, 10)])]}
    a = schedule(items, words, strokes, width=320, height=240, duration=4.0, seed=7)
    b = schedule(items, words, strokes, width=320, height=240, duration=4.0, seed=7)
    assert a == b
    onset = next(item["t0"] for item in a["segments"] if item.get("kind") == "write")
    assert 0.75 <= onset <= 1.15


def test_pen_state_moves_without_pen_down_during_idle() -> None:
    words = [{"i": 0, "text": "filler", "start": .2, "end": .8}]
    items = [{"id": "h0", "type": "hover", "anchor_start": 0, "anchor_end": 0}]
    timeline = schedule(items, words, {}, width=320, height=240, duration=2.0, seed=3)
    states = [pen_state(timeline, time / 10) for time in range(1, 10)]
    assert not any(state.pen_down for state in states)
    assert max(state.x for state in states) - min(state.x for state in states) > 0

