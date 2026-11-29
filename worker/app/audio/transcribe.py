"""WhisperX transcription with bounded, timestamp-safe fallback paths."""

import json
import logging
import math
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.utils.errors import InputError, ModelError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Word:
    i: int
    text: str
    start: float
    end: float
    score: float | None


def make_asr_wav(source: Path, destination: Path, timeout: int = 300) -> float:
    """Convert audio to mono PCM 16 kHz and return the duration from ffprobe."""
    from app.utils.ffprobe import probe_media

    metadata = probe_media(source, timeout=min(timeout, 30))
    duration = float(metadata.get("format", {}).get("duration", 0.0))  # type: ignore[union-attr]
    command = [
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(source), "-vn", "-ac", "1",
        "-ar", "16000", "-c:a", "pcm_s16le", str(destination),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("Audio normalization failed") from exc
    if result.returncode != 0 or not destination.exists():
        logger.error("Audio conversion failed: %s", result.stderr[-2000:])
        raise InputError("Audio could not be converted for transcription")
    return duration


def _is_silent(path: Path, threshold: float = 0.00025) -> bool:
    try:
        with wave.open(str(path), "rb") as wav:
            frames = wav.readframes(wav.getnframes())
            if not frames:
                return True
            width = wav.getsampwidth()
            if width != 2:
                return False
            count = len(frames) // 2
            total = 0.0
            for offset in range(0, len(frames), 2):
                value = int.from_bytes(frames[offset:offset + 2], "little", signed=True) / 32768.0
                total += value * value
            return math.sqrt(total / max(count, 1)) < threshold
    except (OSError, wave.Error):
        return False


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def repair_words(raw_words: list[dict[str, Any]], duration: float) -> list[Word]:
    """Retain all tokens while interpolating malformed or non-monotonic timestamps."""
    if not raw_words:
        return []
    n = len(raw_words)
    starts = [_finite_number(item.get("start")) for item in raw_words]
    ends = [_finite_number(item.get("end")) for item in raw_words]
    # Missing values use nearby known boundaries; if none exist, distribute over the clip.
    known = [starts[i] for i in range(n) if starts[i] is not None]
    known_end = [ends[i] for i in range(n) if ends[i] is not None]
    for i in range(n):
        if starts[i] is None:
            before = next((starts[j] for j in range(i - 1, -1, -1) if starts[j] is not None), None)
            after = next((starts[j] for j in range(i + 1, n) if starts[j] is not None), None)
            starts[i] = ((before + after) / 2 if before is not None and after is not None
                         else before if before is not None
                         else after if after is not None
                         else duration * i / n)
        if ends[i] is None:
            next_start = next((starts[j] for j in range(i + 1, n) if starts[j] is not None), None)
            ends[i] = next_start if next_start is not None else min(duration, (starts[i] or 0) + 0.18)
    del known, known_end
    # Preserve recognizer order and make starts strictly increasing at millisecond resolution.
    fixed: list[Word] = []
    epsilon = min(0.001, duration / max(2 * n, 2))
    previous_start = -epsilon
    for i, item in enumerate(raw_words):
        start = min(max(float(starts[i] or 0.0), 0.0), duration)
        lower_bound = previous_start + epsilon
        upper_bound = max(0.0, duration - epsilon * (n - i - 1))
        start = min(upper_bound, max(start, lower_bound))
        end = min(max(float(ends[i] or start), start), duration)
        text = str(item.get("text", item.get("word", ""))).strip()
        score = _finite_number(item.get("score", item.get("probability")))
        fixed.append(Word(i=i, text=text, start=start, end=end, score=score))
        previous_start = start
    return fixed


def _flatten_whisperx(result: dict[str, Any]) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    for segment in result.get("segments", []):
        segment_words = segment.get("words") or []
        if segment_words:
            words.extend(segment_words)
        else:
            tokens = str(segment.get("text", "")).split()
            start = _finite_number(segment.get("start")) or 0.0
            end = _finite_number(segment.get("end")) or start
            for i, token in enumerate(tokens):
                part = (end - start) / max(len(tokens), 1)
                words.append({"word": token, "start": start + i * part, "end": start + (i + 1) * part})
    return words


def _whisperx(path: Path, model_name: str, device: str, compute_type: str, language: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    import whisperx

    model = whisperx.load_model(model_name, device, compute_type=compute_type, language=language)
    result = model.transcribe(str(path), batch_size=8, language=language)
    detected = str(result.get("language") or language or "en")
    align_model, metadata = whisperx.load_align_model(language_code=detected, device=device)
    result = whisperx.align(
        result.get("segments", []), align_model, metadata, str(path), device,
        return_char_alignments=False,
    )
    return _flatten_whisperx(result), list(result.get("segments", [])), detected


def _faster_whisper(path: Path, model_name: str, device: str, compute_type: str, language: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(str(path), language=language, word_timestamps=True)
    segments: list[dict[str, Any]] = []
    words: list[dict[str, Any]] = []
    for segment in segments_iter:
        seg = {"start": segment.start, "end": segment.end, "text": segment.text}
        segments.append(seg)
        if segment.words:
            words.extend({"word": w.word, "start": w.start, "end": w.end, "score": w.probability} for w in segment.words)
        else:
            tokens = segment.text.split()
            step = (segment.end - segment.start) / max(len(tokens), 1)
            words.extend({"word": token, "start": segment.start + i * step, "end": segment.start + (i + 1) * step}
                         for i, token in enumerate(tokens))
    return words, segments, str(info.language or language or "en")


def transcribe(
    wav_path: Path,
    duration: float,
    *,
    model_name: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    language: str | None = None,
) -> dict[str, Any]:
    """Return transcript JSON data. Silent clips need no model download."""
    if _is_silent(wav_path):
        return {"words": [], "segments": [], "language": language or "unknown", "warnings": ["No speech detected"]}
    raw: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    detected = language or "unknown"
    try:
        raw, segments, detected = _whisperx(wav_path, model_name, device, compute_type, language)
    except Exception:
        logger.warning("WhisperX transcription unavailable; trying faster-whisper", exc_info=True)
        try:
            raw, segments, detected = _faster_whisper(wav_path, model_name, device, compute_type, language)
        except Exception as exc:
            raise ModelError("Speech transcription failed; check the model and device settings") from exc
    words = repair_words(raw, duration)
    return {
        "words": [word.__dict__ for word in words],
        "segments": segments,
        "language": detected,
        "warnings": [] if words else ["No speech detected"],
    }


def write_transcript(path: Path, transcript: dict[str, Any]) -> None:
    path.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
