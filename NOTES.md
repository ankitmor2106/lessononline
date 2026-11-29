# Engineering notes

## Decisions

- The HTTP API uses a process pool so audio models and rendering do not block the event loop. Progress is shared with the parent through each job's `status.json` file; inputs and outputs live in per-job directories.
- The upload page is served by FastAPI at `/`, so it can submit files and poll job status from the same origin without a separate frontend service. PDF questions are rasterized one selected page at a time with Poppler. The default fast-processing option caps the long edge at 1600 px; full detail caps it at 2160 px.
- Web jobs pause after planning so the user can edit or remove written text before rendering. The review only lists text written on the page; pointer movements and page marks are kept out of the review. If no review is submitted within 10 minutes, the original plan is used.
- Input images are EXIF-corrected, flattened on white, capped according to the selected processing option, and even-rounded before OCR and rendering. OCR and all solution layout use the same normalized coordinate system.
- WhisperX is the primary recognizer and aligner. Faster-whisper is used if WhisperX load, transcription, or alignment fails. If both recognizers fail, the job is reported as failed because no transcript exists from which to distribute word times.
- Tesseract word data is used to create token references and padded question keep-outs. An unavailable OCR executable yields an empty token list, as required.
- Annotation planning is built into the worker. It derives supported math writing, spoken given marks, and pointer movement from the aligned transcript and OCR results; it does not call an external planning service.
- The built-in monoline glyph provider avoids external handwriting models. Custom single-character vector paths can override glyphs with `glyphs.json`.
- FFmpeg receives one RGB or RGBA frame at a time through a bounded queue. Skia retains the ink surface and only newly revealed path portions are drawn into it.
- Jobs use a fixed output duration equal to the source narration duration to satisfy the one-frame duration check. The requested extra half-second tail is omitted because it conflicts with that check.

## Alternatives considered

- Pycairo was not selected because the requested Skia path is directly supported by the pinned `skia-python` dependency.
- Poppler CLI tools were selected for PDF rasterization to avoid a second Python PDF rendering stack; Docker installs them with `poppler-utils`.
- In-memory job status alone would be simpler, but per-job JSON status also lets a child process report progress without a database or broker.
- The built-in planner writes only math expressions it can parse from the narration. When it cannot parse a phrase, it follows the speech with the pointer instead of inventing a solution.

## Known limitations and verification status

- This workspace started empty. The reference movie, question image, and narration were not present when the scaffold was created, so reference matching and sample pipeline inspection remain unverified.
- `out/static-preview.png` is a synthetic rendering of the embedded glyph engine and mark styles. I inspected it, but it does not include the user's sample because those files were not present.
- The reference movie, question image, and narration were not present when the scaffold was created, so reference matching and a real sample job remain unverified.
- The upload page and PDF handling are implemented. The worker health endpoint and mocked media pipeline pass, but a browser upload using a real narration recording still needs a sample run.
- The n8n workflow is checked in and imported into the local n8n instance. The browser upload form still needs an end-to-end sample run.
- The worker image rebuilt successfully, `/health` returned `ok`, Python syntax compilation passed, and the full test suite passed (22 tests). Lint and strict type checks have not been run in this verification pass.
- Natural handwriting is approximated with a compact vector stroke alphabet; it is not a learned cursive hand. Hindi narration can be aligned by WhisperX, but the written solution glyph set is strongest for Latin math notation.
- Writable-space estimation currently compares below-question and right-side rectangles from the OCR union; it does not perform a full image-segmentation search for arbitrary blank pockets.
- Verification checks stream presence, duration, even dimensions, and the generated anchor schedule. Image-quality SSIM, pointer-jump analysis, and frame-difference ink-onset measurement still require implementation against the real sample geometry.
