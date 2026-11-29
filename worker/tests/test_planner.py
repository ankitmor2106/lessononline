import json
from pathlib import Path

from app.planner.llm_client import LLMClient
from app.planner.planner import fallback_plan, plan_annotations, semantic_validate, strip_json_fence
from app.planner.schema import Plan


def test_fenced_json_is_stripped_and_schema_validates() -> None:
    raw = '```json\n{"version":1,"language":"en","items":[],"warnings":[]}\n```'
    plan = Plan.model_validate_json(strip_json_fence(raw))
    assert plan.version == 1


def test_fallback_has_only_marks_and_hover() -> None:
    plan = fallback_plan("en", [{"i": 0, "text": "12", "start": 0.0, "end": .2}],
                         [{"id": "t0", "text": "12", "x": 1, "y": 2, "w": 10, "h": 10}])
    assert all(item.type in {"mark", "hover"} for item in plan.items)
    assert not any(item.type == "write" for item in plan.items)


class MockClient(LLMClient):
    def __init__(self, responses: list[str]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    def plan(self, image_path: Path, prompt: str, system: str) -> str:
        self.calls += 1
        return next(self.responses)


def test_retries_bad_json_then_accepts_valid_plan(tmp_path: Path) -> None:
    image = tmp_path / "question.png"
    image.write_bytes(b"synthetic-image")
    good = '{"version":1,"language":"en","items":[{"id":"w0","type":"write","text":"x = 2","anchor_start":0,"anchor_end":0,"reason":"result"}],"warnings":[]}'
    client = MockClient(["not json", f"```json\n{good}\n```"])
    plan = plan_annotations(
        image, [{"i": 0, "text": "two", "start": 0.2, "end": 0.5}], [], {}, "en",
        client, tmp_path / "cache", "mock-model",
    )
    assert client.calls == 2
    assert plan.items[0].type == "write"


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
