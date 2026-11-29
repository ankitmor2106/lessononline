# Lessonline

Lessonline turns a teacher’s spoken explanation into a short lesson video. Upload a question page and narration; the app reads the page, follows the explanation, and writes the solution onto the page with a moving pointer.

## Start the app

The recommended setup uses Docker. Install and start Docker Desktop (or Docker Engine with Docker Compose v2), then run these commands from the project folder:

```sh
docker compose up --build -d
```

Open the upload page at [http://localhost:8000](http://localhost:8000). The first start takes longer while Docker builds the worker. The first transcription may also take extra time while the speech model downloads.

To watch the worker logs:

```sh
docker compose logs -f worker
```

To stop the app:

```sh
docker compose down
```

## Create a lesson video

1. Choose a question image or PDF.
2. If you chose a PDF, enter the page number to use.
3. Choose the narration audio and select its language, or leave language detection on automatic.
4. Choose a red or black pointer, then select **Create my lesson video**.
5. Follow the upload and processing progress. When the video is ready, preview it or download the MP4.

You can stop a queued or running job from the page. The finished lesson is an MP4 with the original question page, written annotations, pointer movement, and narration.

### Supported files

| Input | Formats | Default limit |
| --- | --- | --- |
| Question page | PNG, JPG, JPEG, PDF | 25 MB |
| Narration | MP3, MPEG, MP2, MPGA, WAV, M4A, OGG | 200 MB and 15 minutes |

The PDF upload uses one page at a time. If a file is too large, too long, damaged, or in an unsupported format, the page will show an error.

## How the video is made

The worker prepares the question page, transcribes and aligns the narration, reads printed text with OCR, plans the solution annotations, and draws the writing and pointer in time with the narration. The default handwriting uses a built-in stroke alphabet.

An Anthropic API key is optional. With a key, Lessonline can use the configured language model to plan solution-aware annotations. Without one, it uses a simpler fallback that marks recognized numbers and moves the pointer through the narration.

The upload page creates the MP4 only. An optional transparent WebM layer can be enabled for API or local-script jobs; that adds a second render pass and takes longer.

## Optional configuration

Docker Compose reads project-level variables from a `.env` file. Create one only if you need to change a setting; no `.env` file is required for the basic app.

For example, to enable Anthropic planning, create `.env` in the project folder:

```dotenv
ANTHROPIC_API_KEY=your-api-key
```

After changing `.env`, recreate the worker so it receives the new settings:

```sh
docker compose up -d --force-recreate worker
```

Other settings passed to the worker by Docker Compose are `LLM_MODEL`, `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`, and `JOB_TTL_HOURS`. Defaults are Claude Sonnet 5.5, the `small` Whisper model, CPU with `int8` compute, and 24 hours of job retention. The speech model is cached in a Docker volume between runs.

Keep `.env` private; it is excluded from Git.

## Optional n8n form

Docker Compose also starts n8n at [http://localhost:5678](http://localhost:5678). To use its alternate upload form:

1. Import `n8n/workflow.json` into n8n.
2. Save and activate the workflow.
3. Open the form URL shown by its form trigger and submit a question page and narration.

The workflow saves the MP4 in the shared jobs volume at `/data/jobs/<job-id>/downloaded-result.mp4` inside the n8n container. This form has no PDF page selector, so a PDF upload uses page 1.

## Local development

The worker requires Python 3.11. It also needs FFmpeg, Poppler (`pdfinfo` and `pdftoppm`), and Tesseract with English and Hindi language data. Install the project and its development tools from the project folder:

```sh
python -m pip install -e '.[dev]'
```

Run a single job with an image file and narration audio:

```sh
python scripts/run_local.py \
  --image /path/to/question.png \
  --audio /path/to/narration.mp3 \
  --out /path/to/lesson.mp4 \
  --no-layer
```

The local script accepts PNG or JPEG question images. Use the web page or API for PDF uploads. Remove `--no-layer` if you also need the transparent WebM layer.

## API and job files

The interactive API reference is at [http://localhost:8000/docs](http://localhost:8000/docs). The health endpoint is [http://localhost:8000/health](http://localhost:8000/health).

The main job endpoints are:

- `POST /jobs` — upload a question file and narration.
- `GET /jobs/{job_id}` — read job status and progress.
- `POST /jobs/{job_id}/cancel` — cancel a queued or running job.
- `GET /jobs/{job_id}/result` — download the finished MP4.
- `GET /jobs/{job_id}/preview` — play the finished MP4 in a browser.
- `GET /jobs/{job_id}/debug` — download diagnostic files for a completed job.

Jobs and outputs are stored in the Docker `jobs` volume. They are removed after the configured retention period, which defaults to 24 hours. Save any video you want to keep before then.

## Troubleshooting

- **The page does not open:** Make sure Docker is running, then check `docker compose ps` and `docker compose logs -f worker`.
- **The upload is rejected:** Check the file type and size limits above. Audio must be 15 minutes or shorter by default.
- **Processing seems slow:** The first transcription may download the speech model. Later jobs can reuse the cached model. Check worker logs for the current job stage.
- **The lesson uses fallback annotations:** Set `ANTHROPIC_API_KEY` in `.env` and recreate the worker. Without a key, the fallback mode is expected.

## Project layout

- `worker/app/` — upload API, transcription, OCR, planning, drawing, and video rendering.
- `worker/app/static/index.html` — upload and video preview page.
- `worker/tests/` — automated tests.
- `n8n/workflow.json` — optional n8n upload workflow.
- `scripts/` — local runner and utility scripts.
