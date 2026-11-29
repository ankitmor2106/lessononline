from app.ink.marks import draw_mark


def test_all_mark_types_return_finite_paths() -> None:
    box = [100, 100, 220, 150]
    for kind in ("underline", "wavy", "circle", "box", "arrow", "tick", "highlight"):
        strokes = draw_mark(kind, box, seed=11, item_id=kind)
        assert strokes
        assert all(len(stroke.points) >= 2 for stroke in strokes)
        assert all(abs(x) < 10000 and abs(y) < 10000 for stroke in strokes for x, y in stroke.points)


def test_box_and_circle_are_closed_or_overlap() -> None:
    for kind in ("box", "circle"):
        stroke = draw_mark(kind, [10, 10, 60, 40], seed=1)[0]
        assert ((stroke.points[0][0] - stroke.points[-1][0]) ** 2
                + (stroke.points[0][1] - stroke.points[-1][1]) ** 2) ** .5 < 20
