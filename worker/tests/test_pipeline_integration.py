import shutil
import wave
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.config import Settings
from app.pipeline import run_pipeline
from app.planner.schema import Mark, Plan, Write


@pytest.mark.integration
def test_generated_fixture_runs_through_mocked_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg is required for the media integration check")
    image_path = tmp_path / "question.png"
    image = Image.new("RGB", (320, 240), "white")
    ImageDraw.Draw(image).text((20, 20), "Given x = 2", fill="black")
    image.save(image_path)
    audio_path = tmp_path / "narration.wav"
    with wave.open(str(audio_path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * 32000)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    settings = Settings(job_root=tmp_path / "cache", ffmpeg_timeout_seconds=120)
    words = [
        {"i": 0, "text": "given", "start": 0.2, "end": 0.4, "score": 1.0},
        {"i": 1, "text": "two", "start": 0.5, "end": 0.8, "score": 1.0},
    ]
    monkeypatch.setattr("app.pipeline.transcribe", lambda *args, **kwargs: {
        "words": words, "segments": [], "language": "en", "warnings": [],
    })
    monkeypatch.setattr("app.pipeline.extract_tokens", lambda *args, **kwargs: [{
        "id": "t0", "text": "2", "x": 100, "y": 22, "w": 14, "h": 20,
        "conf": 95.0, "line_id": 0, "block_id": 1,
    }])
    fixture_plan = Plan(version=1, language="en", warnings=[], items=[
        Mark(id="given", type="mark", kind="wavy", target=["t0"], anchor_start=0,
             anchor_end=0, color="red", reason="given value"),
        Write(id="w0", type="write", text="x = 2", anchor_start=1,
              anchor_end=1, reason="solution"),
    ])
    monkeypatch.setattr("app.pipeline.plan_annotations", lambda *args, **kwargs: fixture_plan)
    options = {"fps": 10, "pointer_color": "red", "language": "auto", "handwriting_scale": 1.0,
               "pen_color": "black", "seed": 7, "show_pointer": True,
               "max_write_speed": 0.55, "export_layer": True}
    report = run_pipeline("fixture-job", str(image_path), str(audio_path), str(job_dir),
                          settings.model_dump(mode="python"), options)
    assert report["status"] == "done"
    assert report["verification"]["audio_present"]
    assert report["verification"]["video_present"]
    assert report["verification"]["duration_within_one_frame"]
    assert (job_dir / "result.mp4").exists()
    assert (job_dir / "layer.webm").exists()
    assert (job_dir / "debug.zip").exists()
