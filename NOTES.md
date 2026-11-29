# Engineering notes

## Decisions

- The HTTP API uses a process pool so audio models and rendering do not block the event loop. Progress is shared with the parent through each job's `status.json` file; inputs and outputs live in per-job directories.
- The upload page is served by FastAPI at `/`, so it can submit files and poll job status from the same origin without a separate frontend service. PDF questions are rasterized one selected page at a time with Poppler, capped at 2160 pixels on the long edge before normal image handling.
- Input images are EXIF-corrected, flattened on white, capped at 2160 pixels on the long edge, and even-rounded before OCR and rendering. OCR and all solution layout use the same normalized coordinate system.
- WhisperX is the primary recognizer and aligner. Faster-whisper is used if WhisperX load, transcription, or alignment fails. If both recognizers fail, the job is reported as failed because no transcript exists from which to distribute word times.
- Tesseract word data is used to create token references and padded question keep-outs. An unavailable OCR executable yields an empty token list, as required.
- Anthropic planning is optional at runtime. Its JSON is validated and repaired up to three times; the deterministic fallback never invents a solution and instead underlines recognized numbers and moves the pointer through the transcript.
- The built-in monoline glyph provider avoids external handwriting models. Custom single-character vector paths can override glyphs with `glyphs.json`.
- FFmpeg receives one RGB or RGBA frame at a time through a bounded queue. Skia retains the ink surface and only newly revealed path portions are drawn into it.
- Jobs use a fixed output duration equal to the source narration duration to satisfy the one-frame duration check. The requested extra half-second tail is omitted because it conflicts with that check.

## Alternatives considered

- Pycairo was not selected because the requested Skia path is directly supported by the pinned `skia-python` dependency.
- Poppler CLI tools were selected for PDF rasterization to avoid a second Python PDF rendering stack; Docker installs them with `poppler-utils`.
- In-memory job status alone would be simpler, but per-job JSON status also lets a child process report progress without a database or broker.
- A deterministic fallback that guessed equations from speech was rejected because it could write an incorrect solution. The fallback is intentionally limited to safe OCR marks and pointer motion.

## Known limitations and verification status

- This workspace started empty. The reference movie, question image, and narration were not present when the scaffold was created, so reference matching and sample pipeline inspection remain unverified.
- `out/static-preview.png` is a synthetic rendering of the embedded glyph engine and mark styles. I inspected it, but it does not include the user's sample because those files were not present.
- The host has Python 3.14 but no Python 3.11, Tesseract, WhisperX, Skia, Pillow, NumPy, pytest, Ruff, or mypy installed. Docker is installed but its daemon is not running. Shell network access to PyPI is unavailable. The project pins Python 3.11 and required tools in Docker, but its image could not be built here.
- The upload page and PDF upload handling were added after the previous scaffold checks. The host has Poppler tools, but the FastAPI/Pydantic application dependencies are not installed, so the live webpage-to-worker upload flow still needs a run in the pinned Python 3.11 image.
- The Anthropic API key is unset. Real-model planning and the live integration test remain unverified. The fallback mode is available.
- n8n workflow JSON is authored for n8n 2.x but could not be imported into a running container. Verify binary field names and the HTTP Request response options in the installed n8n minor version.
- The local checks currently possible are Python syntax compilation and standard-library tests for timestamp repair and markup parsing. Full pytest, lint, strict type checks, API tests, media rendering, and Docker integration require the pinned runtime.
- Natural handwriting is approximated with a compact vector stroke alphabet; it is not a learned cursive hand. Hindi narration can be aligned by WhisperX, but the written solution glyph set is strongest for Latin math notation.
- Writable-space estimation currently compares below-question and right-side rectangles from the OCR union; it does not perform a full image-segmentation search for arbitrary blank pockets.
- Verification checks stream presence, duration, even dimensions, and the generated anchor schedule. Image-quality SSIM, pointer-jump analysis, and frame-difference ink-onset measurement still require implementation against the real sample geometry.
