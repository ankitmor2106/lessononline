"""Small, bounded ffprobe helpers."""

import json
import subprocess
from pathlib import Path

from app.utils.errors import InputError


def probe_media(path: Path, timeout: float = 20.0) -> dict[str, object]:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("Could not inspect the uploaded media") from exc
    if result.returncode != 0:
        raise InputError("The uploaded media is corrupt or unsupported")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise InputError("Could not read media metadata") from exc
    duration = float(data.get("format", {}).get("duration", 0.0))  # type: ignore[union-attr]
    if duration <= 0:
        raise InputError("Audio duration must be greater than zero")
    return data
