# Lessonline

Lessonline turns a teacher’s spoken explanation into a lesson video. Upload a question image or PDF and an audio recording. The worker reads the page, transcribes the narration, then writes math and moves a pointer in time with the speech.

The annotation planner is built into the project and does not need an external language-model service.

## Run it with Docker

Docker is the simplest way to run the complete app. Install Docker Desktop (or Docker Engine with Docker Compose v2), open a terminal in this project folder, and run:

```sh
docker compose up --build -d
```

Then open the upload page:

- App: [http://localhost:8000](http://localhost:8000)
- API reference: [http://localhost:8000/docs](http://localhost:8000/docs)
- Health check: [http://localhost:8000/health](http://localhost:8000/health)
- Optional n8n form editor: [http://localhost:5678](http://localhost:5678)

The first startup builds the worker. The first lesson may take longer because the speech-recognition model needs to download; Docker keeps it cached for later jobs.

Useful Docker commands:

```sh
# See whether the services are running
docker compose ps

# Follow worker progress and errors
docker compose logs -f worker

# Stop the app
docker compose down
```

## Create a lesson

1. Select a question image or PDF. For a PDF, enter the page number to use.
2. Select the narration audio and choose its language, or keep automatic detection.
3. Choose the pointer color and select **Create my lesson video**.
4. When the annotation review appears, edit any written text or remove annotations you do not want. Each item stays timed to the spoken words shown with it.
5. Select **Use annotations and make video**, then preview or download the MP4 when it is ready.

The upload page shows upload and processing progress. You can cancel a queued or running job. Fast processing is applied automatically: it keeps the 30 fps animation, uses a quicker MP4 encoder, and limits the question page to 1600 pixels on its longest edge. This reduces the work needed to draw each frame; the MP4 may be larger and very small print may have less detail. The local command-line runner has a `--full-resolution` option for up to 2160 px of page detail.

Annotation review waits for up to 10 minutes. If you do not continue before then, the video proceeds with the original annotations.

| Input | Supported formats | Default limit |
| --- | --- | --- |
| Question page | PNG, JPG, JPEG, PDF | 25 MB |
| Narration | MP3, MPEG, MP2, MPGA, WAV, M4A, OGG | 200 MB and 15 minutes |

Each PDF job uses one page. The page displays an error if a file is too large, too long, damaged, or unsupported.

## Local development without Docker

These steps run the upload website and worker directly on your computer. They are written for macOS or Linux; Windows users can use WSL.

### 1. Install prerequisites

Install Python 3.11 and these system tools using your operating system’s package manager:

- FFmpeg, including `ffmpeg` and `ffprobe`
- Poppler, including `pdfinfo` and `pdftoppm`
- Tesseract OCR, with both English (`eng`) and Hindi (`hin`) language data

Check that the tools are available in your terminal:

```sh
python3.11 --version
ffmpeg -version
ffprobe -version
pdfinfo -v
pdftoppm -v
tesseract --list-langs
```

The Tesseract language list must include `eng` and `hin`.

### 2. Create a Python environment and install the project

Run these commands from the project’s top-level folder (the folder containing `pyproject.toml`):

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

The last step installs the worker and the tools used for development. It can take several minutes because speech recognition has large dependencies. No `.env` file is needed.

### 3. Start the local website

Keep the virtual environment active, then start the app from the project folder:

```sh
python -m uvicorn app.main:app --app-dir worker --reload --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Leave this terminal running while you use the website. Press **Ctrl+C** in that terminal to stop it.

### 4. Run one video directly (optional)

The local command-line runner is useful for checking an image and audio file without using the website. It accepts PNG or JPEG question images; use the website or API when the question is a PDF.

```sh
python scripts/run_local.py \
  --image ./question.png \
  --audio ./narration.mp3 \
  --out ./out/lesson.mp4 \
  --no-layer
```

The MP4 is written to `./out/lesson.mp4`. Remove `--no-layer` if you also want the optional transparent WebM layer. The runner uses the faster 1600 px page size by default; add `--full-resolution` to keep up to 2160 px.

### 5. Run the checks

With the development environment active, run:

```sh
python -m pytest -q
```

## Optional n8n form

Docker Compose starts n8n at [http://localhost:5678](http://localhost:5678). To use its alternate upload form, import `n8n/workflow.json`, save and activate the workflow, then open the form URL shown in its form trigger. The n8n form uses page 1 for PDF uploads.

The workflow saves output inside the shared Docker volume. The n8n container path is `/data/jobs/<job-id>/downloaded-result.mp4`.

## API and saved jobs

The interactive API reference is available at [http://localhost:8000/docs](http://localhost:8000/docs). The main endpoints are:

- `POST /jobs` — upload a question file and narration.
- `GET /jobs/{job_id}` — check job status and progress.
- `POST /jobs/{job_id}/cancel` — cancel a queued or running job.
- `GET /jobs/{job_id}/result` — download the finished MP4.
- `GET /jobs/{job_id}/preview` — play the finished MP4 in a browser.
- `GET /jobs/{job_id}/debug` — download diagnostic files for a completed job.

Docker stores jobs in its `jobs` volume and removes them after 24 hours by default. Download any video you want to keep.

## Configuration

Docker Compose works without a `.env` file. To adjust settings, create `.env` in the project folder. Supported Compose settings are:

| Setting | Default | Purpose |
| --- | --- | --- |
| `WHISPER_MODEL` | `small` | Speech-recognition model |
| `WHISPER_DEVICE` | `cpu` | Device used for speech recognition |
| `WHISPER_COMPUTE_TYPE` | `int8` | Speech-recognition compute type |
| `JOB_TTL_HOURS` | `24` | How long completed jobs are kept |

For quicker CPU transcription, set `WHISPER_MODEL=base`. The smaller model is faster but may miss more words than `small`.

After changing a setting, restart the worker:

```sh
docker compose up -d --force-recreate worker
```

Keep `.env` private; Git ignores it.

## Troubleshooting

- **The page does not open:** Check that Docker is running and that `docker compose ps` shows the worker as healthy.
- **The upload says the connection was interrupted immediately:** Open the app at [http://localhost:8000](http://localhost:8000), not by opening `worker/app/static/index.html` as a file. The file page now redirects automatically.
- **An upload is rejected:** Check the supported formats, file sizes, and 15-minute audio limit above.
- **The page stays on uploading:** Check the worker with `docker compose logs -f worker`, then confirm that the health check at [http://localhost:8000/health](http://localhost:8000/health) reports `ok`.
- **The first job takes a long time:** The speech model may still be downloading. Later jobs can reuse the cached model.
- **The video does not match the explanation:** The built-in planner writes supported math phrases it recognizes and follows the narration with the pointer. Review the transcript and job diagnostics if a phrase was not recognized as intended.

## Project layout

- `worker/app/` — upload API, transcription, OCR, planning, drawing, and video rendering.
- `worker/app/static/index.html` — upload and video preview page.
- `worker/tests/` — automated checks.
- `n8n/workflow.json` — optional n8n upload workflow.
- `scripts/` — local runner and utility scripts.
