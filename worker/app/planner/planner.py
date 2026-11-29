"""Plan generation, bounded repair attempts, semantic checks, and fallback."""

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.planner.llm_client import LLMClient
from app.planner.prompts import PROMPT_VERSION, SYSTEM_PROMPT, make_user_prompt
from app.planner.schema import MAX_PLAN_ITEMS, Hover, Mark, Plan, Write
from app.utils.errors import ModelError, PlanError

logger = logging.getLogger(__name__)

_WORD_PATTERN = re.compile(
    r"\d+(?:[.,]\d+)?|[^\W\d_]+(?:'[^\W\d_]+)?|[=+\-*/×÷√]", re.UNICODE
)
_NUMBER_WORDS = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "thousand": 1000,
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5,
    "panch": 5, "chhe": 6, "cheh": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "barah": 12, "terah": 13, "chaudah": 14, "pandrah": 15,
    "solah": 16, "satrah": 17, "atharah": 18, "unnis": 19, "bees": 20,
    "tees": 30, "chalis": 40, "pachas": 50, "saath": 60, "sattar": 70,
    "assi": 80, "nabbe": 90, "sau": 100, "hazar": 1000, "hazaar": 1000,
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5,
    "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12,
    "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18,
    "उन्नीस": 19, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60,
    "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100, "हजार": 1000,
}
_FILLER_WORDS = {
    "an", "and", "as", "at", "be", "can", "do", "for", "from", "here",
    "i", "in", "is", "it", "let", "me", "now", "of", "okay", "please", "see",
    "so", "that", "the", "then", "this", "to", "uh", "um", "we", "will", "you",
    "ab", "toh", "hai", "hain", "ka", "ki", "ke", "mein", "me", "par", "se",
    "hum", "yahan", "phir", "chaliye", "dekho", "dekhen", "theek", "thik", "aur",
    "और", "अब", "तो", "है", "हैं", "का", "की", "के", "में", "पर", "से", "हम",
    "यह", "इस", "फिर", "चलिए", "देखो", "देखें", "ठीक", "अच्छा",
}
_LABEL_WORDS = {
    "answer", "area", "angle", "cost", "distance", "force", "height", "length", "mass",
    "perimeter", "power", "radius", "result", "solution", "speed", "sum", "time", "total",
    "value", "volume", "width", "uttar", "jawab", "parinaam", "kshetrafal", "doori",
    "samay", "gati", "parimap", "आंसर", "उत्तर", "जवाब", "परिणाम", "क्षेत्रफल", "दूरी",
    "समय", "गति", "परिमाप", "आयतन",
}
_LABEL_TRANSLATIONS = {
    "uttar": "Answer", "jawab": "Answer", "आंसर": "Answer", "उत्तर": "Answer", "जवाब": "Answer",
    "parinaam": "Result", "परिणाम": "Result", "kshetrafal": "Area", "क्षेत्रफल": "Area",
    "doori": "Distance", "दूरी": "Distance", "samay": "Time", "समय": "Time",
    "gati": "Speed", "गति": "Speed", "parimap": "Perimeter", "परिमाप": "Perimeter",
    "आयतन": "Volume",
}
_VARIABLE_TRANSLATIONS = {
    "एक्स": "x", "वाई": "y", "जेड": "z", "ए": "a", "बी": "b", "सी": "c",
    "आर": "r", "टी": "t", "वी": "v",
}
_UNIT_WORDS = {
    "centimeter": "cm", "centimeters": "cm", "centimetre": "cm", "centimetres": "cm",
    "meter": "m", "meters": "m", "metre": "m", "metres": "m", "kilometer": "km",
    "kilometers": "km", "kilometre": "km", "kilometres": "km", "kilogram": "kg",
    "kilograms": "kg", "gram": "g", "grams": "g", "second": "s", "seconds": "s",
    "minute": "min", "minutes": "min", "hour": "h", "hours": "h", "degree": "°",
    "unit": "units", "units": "units",
    "degrees": "°", "मीटर": "m", "सेंटीमीटर": "cm", "किलोमीटर": "km", "किलोग्राम": "kg",
}


def _tokens_for_words(words: list[dict[str, Any]]) -> list[tuple[str, int]]:
    flattened: list[tuple[str, int]] = []
    for index, word in enumerate(words):
        text = str(word.get("text", "")).strip()
        variable_power = re.fullmatch(r"([xyzXYZ])_?([12])", text)
        tokens = [f"{variable_power.group(1).lower()}{variable_power.group(2)}"] if variable_power else [
            token.lower() for token in _WORD_PATTERN.findall(text)
        ]
        flattened.extend((token, index) for token in tokens)
    return flattened


def _is_variable(token: str) -> bool:
    return bool(re.fullmatch(r"[a-z](?:_\d+)?", token))


def _parse_spoken_number(tokens: list[str], start: int) -> tuple[str | None, int]:
    token = tokens[start]
    if re.fullmatch(r"\d+(?:[.,]\d+)?", token):
        return token.replace(",", ""), start + 1
    if token not in _NUMBER_WORDS:
        return None, start
    total = 0
    current = 0
    index = start
    consumed = False
    while index < len(tokens) and index - start < 7:
        current_token = tokens[index]
        if current_token == "and" and consumed:
            next_token = tokens[index + 1] if index + 1 < len(tokens) else ""
            if (current >= 100 or total > 0) and next_token in _NUMBER_WORDS:
                index += 1
                continue
            break
        value = _NUMBER_WORDS.get(current_token)
        if value is None:
            break
        consumed = True
        if value == 100:
            current = max(1, current) * value
        elif value == 1000:
            total += max(1, current) * value
            current = 0
        else:
            current += value
        index += 1
    if not consumed:
        return None, start
    return str(total + current), index


def _spoken_number_positions(words: list[dict[str, Any]]) -> dict[str, int]:
    flattened = _tokens_for_words(words)
    tokens = [token for token, _ in flattened]
    positions: dict[str, int] = {}
    for index, (token, word_index) in enumerate(flattened):
        number, _ = _parse_spoken_number(tokens, index)
        if number is not None:
            positions.setdefault(number, word_index)
    return positions


def _spoken_number_occurrences(words: list[dict[str, Any]]) -> list[tuple[str, int]]:
    flattened = _tokens_for_words(words)
    tokens = [token for token, _ in flattened]
    positions: list[tuple[str, int]] = []
    index = 0
    while index < len(tokens):
        number, next_index = _parse_spoken_number(tokens, index)
        if number is None:
            index += 1
            continue
        positions.append((number, flattened[index][1]))
        index = max(index + 1, next_index)
    return positions


def _replace_phrases(
    tokens: list[str], replacements: list[tuple[tuple[str, ...], str]]
) -> list[str]:
    result: list[str] = []
    index = 0
    while index < len(tokens):
        match = next(
            (entry for entry in replacements
             if tuple(tokens[index:index + len(entry[0])]) == entry[0]),
            None,
        )
        if match:
            result.append(match[1])
            index += len(match[0])
        else:
            result.append(tokens[index])
            index += 1
    return result


def _spoken_math(words: list[dict[str, Any]]) -> tuple[str | None, set[str]]:
    flattened = _tokens_for_words(words)
    raw = [token for token, _ in flattened]
    replacements = [
        (("is", "given", "as"), "="), (("comes", "out", "to", "be"), "="),
        (("is", "equal", "to"), "="), (("equal", "to"), "="),
        (("equals", "to"), "="), (("equals",), "="), (("equal",), "="),
        (("multiplied", "by"), "×"), (("multiply", "by"), "×"),
        (("divided", "by"), "/"), (("barabar", "hai"), "="),
        (("बराबर", "है"), "="), (("square", "root", "of"), "sqrt("),
        (("under", "root", "of"), "sqrt("), (("under", "root"), "sqrt("),
        (("वर्गमूल",), "sqrt("), (("पूरे", "वर्ग"), "WHOLE_SQUARE"),
        (("whole", "square"), "WHOLE_SQUARE"),
        (("to", "the", "power", "of"), "^"), (("greater", "than"), ">"),
        (("less", "than"), "<"), (("plus",), "+"), (("add",), "+"),
        (("added",), "+"), (("jod",), "+"), (("जोड़",), "+"), (("जोड़",), "+"),
        (("minus",), "-"), (("subtract",), "-"), (("ghata",), "-"), (("घटा",), "-"),
        (("subtracted",), "-"), (("times",), "×"), (("into",), "×"),
        (("guna",), "×"), (("गुणा",), "×"), (("over",), "/"), (("per",), "/"),
        (("bhag",), "/"), (("bhaag",), "/"), (("भाग",), "/"),
        (("barabar",), "="), (("बराबर",), "="), (("squared",), "^2"),
        (("square",), "^2"), (("cubed",), "^3"),
        (("therefore",), "=>"), (("hence",), "=>"),
    ]
    # Longest spoken operators must win before shorter one-word replacements.
    tokens = _replace_phrases(raw, replacements)
    number_tokens: list[str] = []
    index = 0
    while index < len(tokens):
        number, next_index = _parse_spoken_number(tokens, index)
        if number is not None:
            number_tokens.append(number)
            index = next_index
        else:
            number_tokens.append(tokens[index])
            index += 1
    tokens = [
        re.sub(r"^([xyz])([12])$", r"\1_\2", token)
        for token in number_tokens
    ]
    # Discard the spoken phrase "z coordinate" when it introduces a later z_2 term.
    compact: list[str] = []
    index = 0
    while index < len(tokens):
        if (re.fullmatch(r"\d+(?:[.,]\d+)?", tokens[index]) and index + 1 < len(tokens)
                and tokens[index + 1] in {"point", "points"}):
            index += 1
            continue
        if tokens[index] in {"x", "y", "z"} and index + 1 < len(tokens) and tokens[index + 1] in {"coordinate", "coordinates"}:
            index += 2
            continue
        compact.append(tokens[index])
        index += 1
    tokens = compact
    for index, token in enumerate(tokens):
        if token not in {"is", "hai", "hain", "है", "हैं", "as"}:
            continue
        previous = tokens[index - 1] if index else ""
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if (_is_variable(previous) or previous in _LABEL_WORDS) and following:
            if following[0].isdigit() or _is_variable(following):
                tokens[index] = "="
    labels = {token for token in tokens if token in _LABEL_WORDS}
    filtered: list[str] = []
    for token in tokens:
        if token in _FILLER_WORDS:
            continue
        if token in _LABEL_WORDS:
            filtered.append(token)
        elif token in _UNIT_WORDS:
            filtered.append(token)
        elif token in {"=", "+", "-", "×", "/", "^", "^2", "^3", ">", "<", "=>", "sqrt(", "WHOLE_SQUARE"}:
            filtered.append(token)
        elif re.fullmatch(r"\d+(?:[.,]\d+)?", token) or _is_variable(token):
            filtered.append(token)
        elif token in _VARIABLE_TRANSLATIONS:
            filtered.append(_VARIABLE_TRANSLATIONS[token])

    index = 0
    while index + 4 < len(filtered):
        if (_is_variable(filtered[index]) and filtered[index + 1] == "="
                and re.fullmatch(r"\d+(?:[.,]\d+)?", filtered[index + 2])
                and filtered[index + 3] == filtered[index + 2]
                and "WHOLE_SQUARE" in filtered[index + 4:]):
            filtered.insert(index + 3, "SUBSTITUTION")
            index += 4
        index += 1

    while "WHOLE_SQUARE" in filtered:
        square_at = filtered.index("WHOLE_SQUARE")
        boundaries = [i for i, token in enumerate(filtered[:square_at])
                      if token in {"sqrt(", "+", "=", "=>", "SUBSTITUTION"}]
        expression_start = boundaries[-1] + 1 if boundaries else 0
        expression = filtered[expression_start:square_at]
        if expression:
            filtered[expression_start:square_at + 1] = ["(", *expression, ")", "^2"]
        else:
            filtered.pop(square_at)
    filtered = [";" if token == "SUBSTITUTION" else token for token in filtered]
    for index in range(len(filtered) - 2):
        if filtered[index] == "+" and _is_variable(filtered[index + 1]) and filtered[index + 2] == "=":
            filtered[index] = ";"
    balanced: list[str] = []
    open_parentheses = 0
    for index, token in enumerate(filtered):
        if token == "=" and open_parentheses and index + 1 < len(filtered) and filtered[index + 1] == "sqrt(":
            balanced.extend(")" for _ in range(open_parentheses))
            open_parentheses = 0
        balanced.append(token)
        if token in {"sqrt(", "("}:
            open_parentheses += 1
        elif token == ")":
            open_parentheses = max(0, open_parentheses - 1)
    filtered = balanced
    tokens = filtered
    # A final plus/minus belongs to the next spoken phrase, not to the line being written.
    while tokens and tokens[-1] in {"+", "-", "×", "/", "=", "=>"}:
        tokens.pop()
    has_operator = any(
        token in {"=", "+", "-", "×", "/", "^", "^2", "^3", ">", "<", "=>", "sqrt("}
        for token in tokens
    )
    has_value = any(re.fullmatch(r"\d+(?:[.,]\d+)?", token) for token in tokens)
    variable_count = sum(_is_variable(token) for token in tokens)
    if "sqrt(" in tokens:
        root_at = tokens.index("sqrt(")
        root_has_value = any(
            re.fullmatch(r"\d+(?:[.,]\d+)?", token) or _is_variable(token)
            for token in tokens[root_at + 1:]
        )
        if not root_has_value:
            return None, labels
    math_like = has_operator and (has_value or variable_count >= 2 or bool(labels))
    if not math_like:
        return None, labels

    output: list[str] = []
    for token in tokens:
        if token in _LABEL_WORDS:
            output.append(_LABEL_TRANSLATIONS.get(token, token.capitalize()))
        elif token in _UNIT_WORDS:
            output.append(_UNIT_WORDS[token])
        elif token in {"=", "+", "-", "×", "/", "^", "^2", "^3", ">", "<", "=>", ";", "sqrt(", "(", ")"}:
            output.append(token)
        elif re.fullmatch(r"\d+(?:[.,]\d+)?", token):
            output.append(token)
        elif _is_variable(token):
            output.append(token)
    text = " ".join(output).strip()
    missing_parentheses = text.count("(") - text.count(")")
    if missing_parentheses > 0:
        text += ")" * missing_parentheses
    if labels and has_value:
        label = next(token for token in tokens if token in _LABEL_WORDS)
        label_text = _LABEL_TRANSLATIONS.get(label, label.capitalize())
        values = output[output.index(label_text) + 1:] if label_text in output else []
        if values and values[0] != "=":
            values.insert(0, "=")
        if values:
            text = f"{label_text} {' '.join(values)}"
    text = re.sub(r"\b([xyz])\s+([12])\b", r"\1_\2", text)
    text = re.sub(r"\s*([()])\s*", r"\1", text)
    text = re.sub(r"\s*\^\s*", "^", text)
    text = re.sub(r"sqrt\(\s+", "sqrt(", text)
    text = re.sub(r"\s+([=+\-/×÷><])\s+", r" \1 ", text)
    text = re.sub(r"\s*;\s*", "; ", text)
    text = re.sub(r"\s*\+\s*", " + ", text)
    text = re.sub(r"\s*=\s*", " = ", text)
    text = re.sub(r"\s+", " ", text).strip()
    missing_parentheses = text.count("(") - text.count(")")
    if missing_parentheses > 0:
        text += ")" * missing_parentheses
    return (text[:120] if text else None), labels


def _speech_chunks(words: list[dict[str, Any]]) -> list[tuple[int, int]]:
    chunks: list[tuple[int, int]] = []
    start = 0
    for index in range(1, len(words)):
        previous = words[index - 1]
        current = words[index]
        previous_end = float(previous.get("end", 0.0))
        current_start = float(current.get("start", previous_end))
        previous_text = str(previous.get("text", ""))
        current_text = str(current.get("text", "")).strip().lower().strip(",.;:!?।")
        gap = current_start - previous_end
        prior_tokens = [token for token, _ in _tokens_for_words(words[start:index])]
        next_text = (
            str(words[index + 1].get("text", "")).strip().lower().strip(",.;:!?।")
            if index + 1 < len(words) else ""
        )
        math_prefix = any(
            token in {"=", "+", "-", "×", "/", "equals", "equal", "x2", "y2", "z2"}
            for token in prior_tokens
        )
        teacher_transition = current_text in {"so", "then", "therefore", "hence", "phir", "तो", "इसलिए"} and not (
            current_text in {"so", "then"} and next_text in {"we", "i"}
            and bool(prior_tokens) and bool(re.fullmatch(r"\d+(?:[.,]\d+)?", prior_tokens[-1]))
        )
        derivation_transition = (
            current_text in {"and", "aur", "और"}
            and next_text in {"we", "i", "will", "also"}
            and math_prefix
            and not (prior_tokens and bool(re.fullmatch(r"\d+(?:[.,]\d+)?", prior_tokens[-1])))
        )
        previous_word = str(previous.get("text", "")).strip().lower()
        trailing_operator = bool(prior_tokens) and prior_tokens[-1] in {
            "=", "+", "-", "×", "/", "^", "=>", "sqrt(",
            "plus", "minus", "times", "into", "over", "jod", "ghata", "गुणा", "जोड़", "जोड़", "घटा",
        }
        waiting_for_root_value = (
            prior_tokens[-2:] in (["under", "root"], ["root", "of"])
            or prior_tokens[-3:] in (["under", "root", "of"], ["square", "root", "of"])
        )
        completing_square = current_text in {"square", "squared"} and (
            bool(re.fullmatch(r"\d+(?:[.,]\d+)?", previous_word))
            or previous_word in _NUMBER_WORDS
            or previous_word in {"x2", "x1", "y2", "y1", "z2", "z1"}
        )
        waiting_for_answer_value = (
            any(token in _LABEL_WORDS for token in prior_tokens)
            and (prior_tokens[-2:] == ["equal", "to"] or prior_tokens[-3:] == ["is", "equal", "to"])
            and (current_text in _NUMBER_WORDS or bool(re.fullmatch(r"\d+(?:[.,]\d+)?", current_text)))
        )
        math_continuation = trailing_operator or waiting_for_root_value or completing_square or waiting_for_answer_value
        after_verb = current_text in {"x2", "y2", "z2"} and previous_word in {"get", "write", "show", "find"}
        completed_square = (
            current_text in {"x2", "y2", "z2"}
            and any(token in {"square", "squared"} for token in prior_tokens)
            and not trailing_operator
        )
        calculation_transition = False
        phrase_duration = current_start - float(words[start].get("start", 0.0))
        if (
            (gap > 0.62 and not math_continuation)
            or re.search(r"[.!?;:।]\s*$", previous_text)
            or index - start >= 32
            or phrase_duration > 12.0
            or teacher_transition
            or derivation_transition
            or after_verb
            or completed_square
            or calculation_transition
        ):
            chunks.append((start, index - 1))
            start = index
    chunks.append((start, len(words) - 1))
    return chunks


def _matched_ocr_ids(words: list[dict[str, Any]], ocr_tokens: list[dict[str, Any]]) -> list[str]:
    spoken = {
        token for token, _ in _tokens_for_words(words)
        if len(token) > 1 and token not in _FILLER_WORDS
    }
    matches = []
    for token in ocr_tokens:
        text = str(token.get("text", "")).lower()
        parts = set(_WORD_PATTERN.findall(text))
        if parts & spoken:
            matches.append(str(token["id"]))
    return matches[:8]


def _spoken_option_choice(words: list[dict[str, Any]]) -> tuple[str, int] | None:
    for index, word in enumerate(words):
        if str(word.get("text", "")).strip().lower().strip(".,:;!?()") != "option":
            continue
        for candidate_index in range(index + 1, min(len(words), index + 5)):
            candidate = re.sub(r"[^A-Za-z]", "", str(words[candidate_index].get("text", ""))).upper()
            if candidate in {"A", "B", "C", "D", "E", "F", "G", "H"}:
                return candidate, candidate_index
    return None


def strip_json_fence(raw: str) -> str:
    text = raw.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else text


def semantic_validate(plan: Plan, words: list[dict[str, Any]], ocr_tokens: list[dict[str, Any]]) -> Plan:
    valid_ids = {str(token["id"]) for token in ocr_tokens}
    count = len(words)
    previous_start = -1
    previous_end = -1
    fixed = []
    seen_ids: set[str] = set()
    written_ids: set[str] = set()
    new_warnings = list(plan.warnings)
    for item in plan.items:
        if item.id in seen_ids:
            raise PlanError(f"Duplicate item id {item.id}")
        if count == 0:
            raise PlanError("A plan with actions requires at least one transcript word")
        start = min(max(item.anchor_start, 0), count - 1)
        end = min(max(item.anchor_end, start), count - 1)
        if start < previous_start - 1:
            raise PlanError("Plan items are not in narration order")
        if end < previous_end - 1:
            raise PlanError("Plan item end anchors move backwards")
        previous_start = start
        previous_end = end
        if isinstance(item, Write):
            if not item.text.strip():
                raise PlanError("Write item text cannot be empty")
            if item.connector_from and item.connector_from not in written_ids:
                new_warnings.append(f"Removed unresolved connector source from {item.id}")
                item = item.model_copy(update={"connector_from": None})
        if isinstance(item, Mark):
            if isinstance(item.target, list):
                target = [token_id for token_id in item.target if token_id in valid_ids]
                if not target:
                    logger.warning("Dropping mark %s because no OCR targets resolve", item.id)
                    continue
                item = item.model_copy(update={"target": target})
            elif item.target not in valid_ids and item.target not in written_ids:
                logger.warning("Dropping mark %s with unknown target", item.id)
                continue
        if isinstance(item, Hover) and isinstance(item.target, list):
            target = [token_id for token_id in item.target if token_id in valid_ids]
            item = item.model_copy(update={"target": target or None})
        elif isinstance(item, Hover) and item.target is not None and item.target not in valid_ids and item.target not in written_ids:
            item = item.model_copy(update={"target": None})
        if isinstance(item, Mark) and item.arrow_to and item.arrow_to not in written_ids:
            new_warnings.append(f"Removed unresolved arrow destination from {item.id}")
            item = item.model_copy(update={"arrow_to": None})
        fixed.append(item.model_copy(update={"anchor_start": start, "anchor_end": end}))
        seen_ids.add(item.id)
        if isinstance(item, Write):
            written_ids.add(item.id)
    return plan.model_copy(update={"items": fixed, "warnings": new_warnings[:30]})


def fallback_plan(
    language: str,
    words: list[dict[str, Any]],
    ocr_tokens: list[dict[str, Any]],
    space: dict[str, Any] | None = None,
) -> Plan:
    """Mark spoken givens and write equation-like narration when a page layout is available."""
    if not words:
        return Plan(version=1, language=language or "unknown", items=[], warnings=["No speech words available; annotations are empty"])
    option_lines = {
        token.get("line_id") for token in ocr_tokens
        if re.fullmatch(r"(?:\([A-H]\)|[A-H][).:])", str(token.get("text", "")).strip(), flags=re.IGNORECASE)
        and token.get("line_id") is not None
    }
    numbers = [
        token for token in ocr_tokens
        if re.search(r"\d", str(token.get("text", ""))) and token.get("line_id") not in option_lines
    ]
    if space is None:
        items: list[Any] = []
        for i, token in enumerate(numbers[:30]):
            items.append(Mark(
                id=f"given{i}", type="mark", kind="wavy", target=[str(token["id"])],
                anchor_start=0, anchor_end=0, color="red", reason="Numeric data detected in the question",
            ))
        hover_count = min(len(words), MAX_PLAN_ITEMS - len(items))
        for i in range(hover_count):
            start = i * len(words) // hover_count
            end = ((i + 1) * len(words) // hover_count) - 1
            items.append(Hover(
                id=f"hover{i}", type="hover", target=None, anchor_start=start, anchor_end=end,
                reason="Fallback motion while narration is spoken",
            ))
        return Plan(version=1, language=language or "unknown", items=items,
                    warnings=["LLM plan unavailable; used deterministic hover fallback"])

    line_grid = space.get("line_grid", [])
    available_lines = len(line_grid) if isinstance(line_grid, list) and line_grid else 1
    line_limit = max(1, min(8, available_lines))
    actions: list[dict[str, Any]] = []
    write_count = 0
    for start, end in _speech_chunks(words):
        phrase = words[start:end + 1]
        expression, labels = _spoken_math(phrase)
        matched = _matched_ocr_ids(phrase, ocr_tokens)
        if expression:
            actions.append({
                "type": "write", "text": expression, "start": start, "end": end,
                "targets": matched,
                "box_final": bool(labels & {"answer", "result", "solution", "uttar", "jawab", "उत्तर", "जवाब"}),
            })
            write_count += 1
        else:
            actions.append({"type": "hover", "start": start, "end": end, "targets": matched})

    write_indices = [index for index, action in enumerate(actions) if action["type"] == "write"]
    if len(write_indices) > line_limit:
        keep = set(write_indices[:line_limit])
        final_index = next((index for index in reversed(write_indices) if actions[index].get("box_final")), None)
        if final_index is not None and final_index not in keep:
            keep.remove(write_indices[line_limit - 1])
            keep.add(final_index)
        for index in write_indices:
            if index not in keep:
                actions[index]["type"] = "hover"
                actions[index].pop("text", None)
                actions[index].pop("box_final", None)
        write_count = len(keep)

    # Keep long narrations under the schema limit by joining adjacent filler spans.
    spoken_numbers = _spoken_number_positions(words)
    numeric_tokens = numbers[:24]
    marks: list[dict[str, Any]] = []
    for token in numeric_tokens:
        raw_number = re.search(r"\d+(?:[.,]\d+)?", str(token.get("text", "")))
        if not raw_number:
            continue
        normalized_number = raw_number.group(0).replace(",", "")
        try:
            parsed_number = float(normalized_number)
            normalized_number = str(int(parsed_number)) if parsed_number.is_integer() else str(parsed_number)
        except ValueError:
            pass
        spoken_at = spoken_numbers.get(normalized_number)
        if spoken_at is not None:
            marks.append({"target": str(token["id"]), "anchor_start": spoken_at, "anchor_end": spoken_at})

    spoken_choice = _spoken_option_choice(words)
    choice_mark: dict[str, Any] | None = None
    if spoken_choice:
        choice_letter, choice_index = spoken_choice
        choice_target = next((token for token in ocr_tokens
                              if token.get("line_id") in option_lines
                              and choice_letter.lower() in {part.lower() for part in _WORD_PATTERN.findall(str(token.get("text", "")))}), None)
        if choice_target:
            choice_mark = {"target": str(choice_target["id"]), "anchor_start": choice_index, "anchor_end": choice_index}

    option_anchor_targets: dict[int, list[str]] = {}
    option_numeric_tokens = [token for token in ocr_tokens
                             if token.get("line_id") in option_lines and re.search(r"\d", str(token.get("text", "")))]
    option_start = next((index for index, word in enumerate(words)
                         if str(word.get("text", "")).strip().lower().strip(".,:;!?()") in {"option", "options"}), -1)
    occurrences = ([(number, index) for number, index in _spoken_number_occurrences(words) if index > option_start]
                   if option_start >= 0 else [])
    used_occurrences: set[int] = set()
    spoken_option_rows: list[tuple[int, Any]] = []
    for token in sorted(option_numeric_tokens, key=lambda entry: int(entry.get("line_id", 0))):
        raw_number = re.search(r"\d+(?:[.,]\d+)?", str(token.get("text", "")))
        if not raw_number:
            continue
        value = raw_number.group(0).replace(",", "")
        try:
            parsed = float(value)
            value = str(int(parsed)) if parsed.is_integer() else str(parsed)
        except ValueError:
            pass
        match = next(((number, index) for number, index in occurrences
                      if number == value and index not in used_occurrences), None)
        if match:
            number, index = match
            used_occurrences.add(index)
            spoken_option_rows.append((index, token))
            option_anchor_targets.setdefault(index, []).append(str(token["id"]))
    for row_index, (spoken_at, token) in enumerate(spoken_option_rows):
        next_number = spoken_option_rows[row_index + 1][0] if row_index + 1 < len(spoken_option_rows) else len(words)
        unit_index = next((index for index in range(spoken_at + 1, next_number)
                           if str(words[index].get("text", "")).strip().lower().strip(".,:;!?()")
                           in {"unit", "units"}), None)
        if unit_index is not None:
            unit_token = next((entry for entry in ocr_tokens
                               if entry.get("line_id") == token.get("line_id")
                               and str(entry.get("text", "")).strip().lower() in {"unit", "units"}), None)
            if unit_token:
                option_anchor_targets.setdefault(unit_index, []).append(str(unit_token["id"]))

    protected_anchors = {mark["anchor_start"] for mark in marks}
    if choice_mark:
        protected_anchors.add(choice_mark["anchor_start"])
    protected_anchors.update(option_anchor_targets)
    mark_anchors = {mark["anchor_start"] for mark in marks}
    if choice_mark:
        mark_anchors.add(choice_mark["anchor_start"])
    split_actions: list[dict[str, Any]] = []

    def append_hover(start: int, end: int, targets: list[str] | None = None) -> None:
        segment_words = words[start:end + 1]
        split_actions.append({
            "type": "hover", "start": start, "end": end,
            "targets": targets if targets is not None else _matched_ocr_ids(segment_words, ocr_tokens),
        })

    for action in actions:
        if action["type"] != "hover":
            split_actions.append(action)
            continue
        start, end = int(action["start"]), int(action["end"])
        anchors = sorted(anchor for anchor in protected_anchors if start <= anchor <= end)
        cursor = start
        for anchor in anchors:
            if cursor < anchor:
                append_hover(cursor, anchor - 1)
            if anchor in option_anchor_targets and anchor not in mark_anchors:
                append_hover(anchor, anchor, option_anchor_targets[anchor])
            cursor = anchor + 1
        if cursor <= end:
            append_hover(cursor, end)
    actions = split_actions

    max_actions = max(1, MAX_PLAN_ITEMS - len(marks) - bool(choice_mark) - min(line_limit, write_count))
    while len(actions) > max_actions:
        pair = next((index for index in range(len(actions) - 1)
                     if actions[index]["type"] == actions[index + 1]["type"] == "hover"
                     and not any(actions[index]["end"] < anchor < actions[index + 1]["start"]
                                 for anchor in protected_anchors)), None)
        if pair is None:
            disposable = next((index for index in range(len(actions) - 1, -1, -1)
                               if actions[index]["type"] == "hover"), None)
            if disposable is None:
                break
            actions.pop(disposable)
            continue
        first, second = actions[pair], actions[pair + 1]
        first["end"] = second["end"]
        first["targets"] = list(dict.fromkeys([*first.get("targets", []), *second.get("targets", [])]))[:8]
        actions.pop(pair + 1)

    events: list[tuple[int, int, int, Any]] = []
    for i, mark in enumerate(marks):
        item = Mark(
            id=f"given{i}", type="mark", kind="wavy", target=[mark["target"]],
            anchor_start=mark["anchor_start"], anchor_end=mark["anchor_end"], color="red",
            reason="Given value highlighted when it is discussed",
        )
        events.append((item.anchor_start, item.anchor_end, 0, item))

    if choice_mark:
        item = Mark(
            id="correct-option", type="mark", kind="circle", target=[choice_mark["target"]],
            anchor_start=choice_mark["anchor_start"], anchor_end=choice_mark["anchor_end"], color="red",
            reason="Spoken answer choice circled when selected",
        )
        events.append((item.anchor_start, item.anchor_end, 0, item))

    output_line = 0
    for i, action in enumerate(actions):
        start, end = int(action["start"]), int(action["end"])
        if action["type"] == "write":
            item_id = f"speech{output_line}"
            item = Write(
                id=item_id, type="write", text=str(action["text"]), anchor_start=start, anchor_end=end,
                line_hint=output_line, color="black", connector_from=None,
                reason="Equation or result written as it is explained",
            )
            events.append((start, end, 1, item))
            if action.get("box_final"):
                box = Mark(
                    id=f"final{output_line}", type="mark", kind="box", target=item_id,
                    anchor_start=start, anchor_end=end, color="black",
                    reason="Final answer boxed after it is spoken",
                )
                events.append((start, end, 2, box))
            output_line += 1
        else:
            item = Hover(
                id=f"hover{i}", type="hover", target=action.get("targets") or None,
                anchor_start=start, anchor_end=end,
                reason="Pointer follows the spoken explanation without writing filler",
            )
            events.append((start, end, 1, item))

    events.sort(key=lambda event: (event[0], event[1], event[2]))
    items = [event[3] for event in events][:MAX_PLAN_ITEMS]
    return Plan(
        version=1, language=language or "unknown", items=items,
        warnings=["LLM plan unavailable; wrote equation-like narration and hovered filler speech"],
    )


def _cache_key(image_path: Path, words: list[dict[str, Any]], prompt_version: str, model: str, language: str) -> str:
    digest = hashlib.sha256(image_path.read_bytes())
    digest.update(json.dumps(words, ensure_ascii=False, sort_keys=True).encode())
    digest.update(prompt_version.encode())
    digest.update(model.encode())
    digest.update(language.encode())
    return digest.hexdigest()


def plan_annotations(
    image_path: Path,
    words: list[dict[str, Any]],
    ocr_tokens: list[dict[str, Any]],
    space: dict[str, Any],
    language: str,
    client: LLMClient | None,
    cache_dir: Path,
    model: str,
    max_attempts: int = 3,
) -> Plan:
    key = _cache_key(image_path, words, PROMPT_VERSION, model, language)
    cache_path = cache_dir / f"plan-{key}.json"
    cache_dir.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        try:
            cached = Plan.model_validate_json(cache_path.read_text(encoding="utf-8"))
            return semantic_validate(cached, words, ocr_tokens)
        except (ValidationError, PlanError, OSError):
            cache_path.unlink(missing_ok=True)
    if client is None:
        return fallback_plan(language, words, ocr_tokens, space)
    user_prompt = make_user_prompt(words, ocr_tokens, space, Plan.model_json_schema(), language)
    last_error = "unknown planning error"
    for attempt in range(max_attempts):
        prompt = user_prompt if attempt == 0 else f"{user_prompt}\n\nRepair the prior response. Validation error: {last_error}"
        try:
            raw = strip_json_fence(client.plan(image_path, prompt, SYSTEM_PROMPT))
            parsed = Plan.model_validate_json(raw)
            result = semantic_validate(parsed, words, ocr_tokens)
            cache_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            return result
        except ModelError:
            last_error = "The planning service request failed; try again and return valid JSON."
            logger.warning("Planning service request failed on attempt %d/%d", attempt + 1, max_attempts)
        except (ValidationError, PlanError, json.JSONDecodeError) as exc:
            last_error = str(exc)[:1500]
            logger.warning("Plan validation failed on attempt %d/%d: %s", attempt + 1, max_attempts, last_error)
    result = fallback_plan(language, words, ocr_tokens, space)
    result = result.model_copy(update={"warnings": [*result.warnings, "LLM output invalid after repair attempts"]})
    return result
