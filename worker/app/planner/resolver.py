"""Resolve symbolic plan targets into pixel rectangles."""

from typing import Any

from app.planner.schema import Hover, Mark, Plan, Write


def resolve_targets(
    plan: Plan,
    tokens: list[dict[str, Any]],
    padding: int = 6,
    write_boxes: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    by_id = {str(token["id"]): token for token in tokens}
    written = write_boxes or {}
    resolved: list[dict[str, Any]] = []
    warnings = list(plan.warnings)
    for item in plan.items:
        record = item.model_dump(mode="json")
        if isinstance(item, Write):
            resolved.append(record)
            continue
        if not isinstance(item, Mark):
            if isinstance(item, Hover) and item.target is not None:
                if isinstance(item.target, list):
                    matching = [by_id[token_id] for token_id in item.target if token_id in by_id]
                    if matching:
                        record["box"] = [
                            min(int(token["x"]) for token in matching) - padding,
                            min(int(token["y"]) for token in matching) - padding,
                            max(int(token["x"]) + int(token["w"]) for token in matching) + padding,
                            max(int(token["y"]) + int(token["h"]) for token in matching) + padding,
                        ]
                    else:
                        record["target"] = None
                elif item.target in written:
                    record["box"] = written[item.target]
                elif item.target in by_id:
                    token = by_id[item.target]
                    record["box"] = [
                        int(token["x"]) - padding, int(token["y"]) - padding,
                        int(token["x"]) + int(token["w"]) + padding,
                        int(token["y"]) + int(token["h"]) + padding,
                    ]
                else:
                    record["target"] = None
            resolved.append(record)
            continue
        if isinstance(item.target, list):
            matching = [by_id[token_id] for token_id in item.target if token_id in by_id]
            if not matching:
                warnings.append(f"Dropped mark {item.id}: target did not resolve")
                continue
            box = [
                min(int(token["x"]) for token in matching) - padding,
                min(int(token["y"]) for token in matching) - padding,
                max(int(token["x"]) + int(token["w"]) for token in matching) + padding,
                max(int(token["y"]) + int(token["h"]) for token in matching) + padding,
            ]
        elif item.target in written:
            box = written[item.target]
        else:
            warnings.append(f"Dropped mark {item.id}: reference did not resolve")
            continue
        record["box"] = box
        if item.arrow_to and item.arrow_to in written:
            record["arrow_to_box"] = written[item.arrow_to]
        resolved.append(record)
    return {"version": plan.version, "language": plan.language, "items": resolved, "warnings": warnings}
