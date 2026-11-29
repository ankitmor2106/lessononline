# Teacher Annotation Video System

Create a fixed-background MP4 from a question image or PDF and teacher narration. The worker transcribes speech, reads question text with Tesseract, plans concise solution annotations, draws those annotations stroke by stroke, and streams frames to FFmpeg. It saves debug artifacts; alpha WebM layer export is optional and disabled by default to avoid rendering every frame twice.

## Requirements

- Docker Desktop with Compose v2.
- An Anthropic API key for solution-aware annotation. Without one, the pipeline uses the deterministic fallback: red underlines for OCR-detected numbers and pointer motion through the narration.
- Sample inputs can be placed in `assets/reference/1.mov`, `assets/sample/question.png`, and `assets/sample/narration.mp3`. The upload page and API accept PNG/JPG/PDF question files and MP3/MPEG, WAV, M4A, or OGG narration. For a PDF, select the page to annotate.

## Run with Docker

```sh
cp .env.example .env
# Add ANTHROPIC_API_KEY to .env for solution planning.
docker compose up --build
```

Open `http://localhost:8000` for the upload page. Choose a question image or PDF page, add narration, and create the video. You can preview and download the MP4 when processing finishes.

You can also open `http://localhost:5678`, import `n8n/workflow.json`, and use the **Upload question and narration** form. The final video is written to the shared `jobs` volume.

The worker API is available at `http://localhost:8000`. `GET /health` reports FFmpeg, Tesseract language data, WhisperX imports, and whether Anthropic planning is configured.

Jobs can be cancelled while queued or running with `POST /jobs/{job_id}/cancel`. Cancellation is cooperative during model calls and stops rendering at the next frame boundary.

## Local run

Use Python 3.11 and install the pinned project dependencies, then install FFmpeg, Poppler (`pdfinfo` and `pdftoppm`), and Tesseract with the `eng` and `hin` language packs on the host:

```sh
python -m pip install -e '.[dev]'
python scripts/run_local.py --image assets/sample/question.png --audio assets/sample/narration.mp3 --out out.mp4
```

Generate a known test narration with `scripts/make_test_audio.sh`. The test suite uses a mocked planner by default; live Anthropic checks are marked `live` and need an API key.

For a dependency-light visual check of the monoline glyph and mark style, run `python scripts/render_static_preview.py --out out/static-preview.png`. This is a synthetic example; it does not replace review with the supplied sample assets.

## Outputs

- `result.mp4`: H.264 video with AAC narration.
- `layer.webm`: optional VP9 annotation and pointer layer with alpha (when enabled).
- `plan.json`, `transcript.json`, `ocr.json`, `space.json`, `pen_timeline.json`, `strokes.json`, `report.json`, and `debug.zip` are available in each job directory.

## Custom glyphs

Set `GLYPH_JSON` to a JSON file mapping one-character keys to normalized stroke arrays. For example:

```json
{"A": [[[0.05, 1.0], [0.5, 0.0], [0.95, 1.0]], [[0.22, 0.62], [0.78, 0.62]]]}
```

Each coordinate is in an em box: x runs from 0 to 1, y runs from the top (0) to baseline (1). A character may have multiple pen strokes. Missing characters use a clean fallback glyph.

## n8n form screenshots

To document the installed n8n version, open the imported workflow, capture the form editor with its four fields visible, then capture a successful execution showing the submitted job id and the saved MP4 node. Store those images in `docs/screenshots/` and add them here. n8n node parameters can vary by minor release; confirm the form and multipart field mapping after import.
