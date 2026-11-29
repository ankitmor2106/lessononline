from app.planner.planner import build_annotation_plan, plan_annotations, semantic_validate
from app.planner.schema import Plan


def test_planner_without_writing_space_uses_safe_marks_and_pointer() -> None:
    plan = build_annotation_plan("en", [{"i": 0, "text": "12", "start": 0.0, "end": .2}],
                                 [{"id": "t0", "text": "12", "x": 1, "y": 2, "w": 10, "h": 10}])
    assert all(item.type in {"mark", "hover"} for item in plan.items)
    assert not any(item.type == "write" for item in plan.items)


def test_plan_annotations_uses_builtin_math_planner() -> None:
    words = [
        {"i": 0, "text": "x", "start": 0.0, "end": .2},
        {"i": 1, "text": "equals", "start": .2, "end": .4},
        {"i": 2, "text": "two", "start": .4, "end": .6},
    ]
    plan = plan_annotations(words, [], {"line_grid": [[0, 30]], "primary_region": [0, 0, 100, 100]}, "en")
    writes = [item for item in plan.items if item.type == "write"]
    assert writes
    assert writes[0].text == "x = 2"
    assert "built-in planner" in plan.warnings[0]


def test_semantic_validation_clamps_indices_and_drops_unknown_tokens() -> None:
    plan = Plan.model_validate({
        "version": 1, "language": "en", "warnings": [],
        "items": [{"id": "w0", "type": "write", "text": "x=1", "anchor_start": 8,
                   "anchor_end": 9, "reason": "solution"}],
    })
    fixed = semantic_validate(plan, [{"i": 0, "start": 0, "end": 1}], [])
    assert fixed.items[0].anchor_start == 0
    assert fixed.items[0].anchor_end == 0


def test_duplicate_plan_ids_are_rejected() -> None:
    try:
        Plan.model_validate({"version": 1, "language": "en", "warnings": [], "items": [
            {"id": "w0", "type": "hover", "anchor_start": 0, "anchor_end": 0},
            {"id": "w0", "type": "hover", "anchor_start": 0, "anchor_end": 0},
        ]})
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate ids should be rejected")
