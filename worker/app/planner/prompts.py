"""Versioned planning instructions sent with transcript and image context."""

import json

PROMPT_VERSION = "teacher-annotation-v2-live-teacher-sync"

SYSTEM_PROMPT = """You are a careful teacher annotating a fixed question slide while speaking.
Return only one JSON object matching the supplied schema. Do not use markdown fences.
Use indexed transcript words as anchors. Never invent timestamps or pixel coordinates.

Teach on the page, do not create subtitles. For each mathematical statement or result that
the teacher explains, write one compact handwritten line at the matching words. Keep an
action anchored to the smallest phrase that justifies it, so ink begins as the words are
spoken. Use standard notation instead of prose: “x is equal to five” becomes “x = 5”.
Skip greetings, repetition, pauses, and filler; use hover actions during those spans. Keep
each line short enough to be written naturally before the next step. Link each derivation
line to the prior line with connector_from when appropriate.

Follow the teacher's narration if it differs from your own solution, and explain any
discrepancy in warnings. Mark a given value when it is first discussed (red wavy underline),
underline a key question term when it is discussed, and box the final written answer only
after it is spoken. Only target OCR ids or a prior written item id. Keep actions in
narration order and include a short reason for every action.

The writable region and line grid are hard bounds. Use a few clear solution lines and leave
the question untouched. Mini markup supports ^ and _ scripts, frac(num,den), sqrt(expr),
=>, ->, ~, and \\n.
"""


def make_user_prompt(
    words: list[dict[str, object]],
    ocr_tokens: list[dict[str, object]],
    space: dict[str, object],
    schema: dict[str, object],
    language: str,
) -> str:
    indexed = "\n".join(
        f"[{int(word['i'])}] {str(word['text'])} ({float(word['start']):.3f}-{float(word['end']):.3f})"
        for word in words
    )
    canvas = space.get("canvas", {})
    width = max(float(canvas.get("width", 1)), 1.0) if isinstance(canvas, dict) else 1.0
    height = max(float(canvas.get("height", 1)), 1.0) if isinstance(canvas, dict) else 1.0
    normalized_tokens = []
    for token in ocr_tokens:
        x, y, w, h = (float(token[key]) for key in ("x", "y", "w", "h"))
        normalized_tokens.append({
            "id": token["id"], "text": token["text"],
            "box": [round(x / width, 6), round(y / height, 6), round(w / width, 6), round(h / height, 6)],
            "conf": token.get("conf"), "line_id": token.get("line_id"), "block_id": token.get("block_id"),
        })
    return "\n".join([
        f"Build a live-teacher-style annotation plan in language {language} for this question and narration.",
        "Write equations and results on the spoken phrase that explains them; do not write subtitles or filler.",
        "Transcript words (indices are the only timing anchors; timestamps are included for context):", indexed or "(no speech)",
        "OCR tokens with ids and normalized boxes [x, y, width, height]:",
        json.dumps(normalized_tokens, ensure_ascii=False),
        "Writable region and line grid:", json.dumps(space, ensure_ascii=False),
        "Required JSON schema:", json.dumps(schema, ensure_ascii=False),
    ])
