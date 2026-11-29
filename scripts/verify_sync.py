#!/usr/bin/env python3
"""Check rendered stream metadata and optional anchor-onset timing."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def probe(path: Path) -> dict[str, object]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=20, check=False,
    )
    if result.returncode:
        raise RuntimeError("ffprobe could not read the output")
    return json.loads(result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()
    video = probe(args.video)
    streams = video.get("streams", [])
    duration = float(video.get("format", {}).get("duration", 0.0))
    has_video = any(stream.get("codec_type") == "video" for stream in streams)
    has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
    checks = {"video_present": has_video, "audio_present": has_audio, "duration": duration}
    if args.audio:
        audio = probe(args.audio)
        audio_duration = float(audio.get("format", {}).get("duration", 0.0))
        checks["audio_duration"] = audio_duration
        checks["duration_within_one_frame"] = abs(duration - audio_duration) <= 1 / args.fps + 0.02
    if args.transcript and args.plan:
        transcript = json.loads(args.transcript.read_text(encoding="utf-8"))
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        anchors = []
        for item in plan.get("items", []):
            if item.get("type") == "write":
                index = int(item["anchor_start"])
                word = transcript["words"][index]
                anchors.append({"item": item["id"], "anchor_start": word["start"],
                                "expected_ink_start": max(0.0, word["start"] - 0.10)})
        checks["write_anchors"] = anchors
        checks["sync_measurement"] = "Anchors listed; frame-difference sampling requires a writable-region mask and is not inferred from metadata alone."
    sys.stdout.write(json.dumps(checks, indent=2) + "\n")
    return 0 if has_video and has_audio and checks.get("duration_within_one_frame", True) else 1


if __name__ == "__main__":
    sys.exit(main())
