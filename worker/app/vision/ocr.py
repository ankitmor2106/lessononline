"""Word-level Tesseract OCR with safe empty-result fallback."""

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def extract_tokens(image_path: Path, languages: str = "eng+hin", timeout: float = 30.0) -> list[dict[str, Any]]:
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.warning("pytesseract or Pillow is unavailable; OCR will be empty")
        return []
    try:
        with Image.open(image_path) as image:
            data = pytesseract.image_to_data(
                image.convert("RGB"), lang=languages, output_type=pytesseract.Output.DICT,
                timeout=timeout,
            )
    except (OSError, RuntimeError, pytesseract.TesseractNotFoundError):
        logger.warning("Tesseract OCR failed; continuing with an empty token list", exc_info=True)
        return []
    tokens: list[dict[str, Any]] = []
    groups: dict[tuple[int, int, int], int] = {}
    for i, raw_text in enumerate(data.get("text", [])):
        text = str(raw_text).strip()
        try:
            confidence = float(data["conf"][i])
        except (ValueError, TypeError, IndexError):
            continue
        if not text or confidence < 30:
            continue
        block = int(data["block_num"][i])
        paragraph = int(data["par_num"][i])
        line = int(data["line_num"][i])
        key = (block, paragraph, line)
        line_id = groups.setdefault(key, len(groups))
        tokens.append({
            "id": f"t{len(tokens)}", "text": text,
            "x": int(data["left"][i]), "y": int(data["top"][i]),
            "w": int(data["width"][i]), "h": int(data["height"][i]),
            "conf": confidence, "line_id": line_id, "block_id": block,
        })
    return tokens
