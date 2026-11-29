"""Small, bounded PDF page inspection and rasterization helpers."""

import re
import subprocess
from pathlib import Path

from app.utils.errors import InputError


def render_pdf_page(
    source: Path, destination: Path, page_number: int, timeout: int = 30, max_edge: int = 2160,
) -> int:
    """Render one PDF page to a size-limited PNG and return the document page count."""
    try:
        with source.open("rb") as pdf_file:
            header = pdf_file.read(1024)
    except OSError as exc:
        raise InputError("PDF could not be read") from exc
    if b"%PDF-" not in header:
        raise InputError("File is not a valid PDF")

    try:
        info = subprocess.run(
            ["pdfinfo", str(source)], capture_output=True, text=True, timeout=min(timeout, 15), check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError("PDF support is unavailable or the document could not be read") from exc
    if info.returncode != 0:
        raise InputError("PDF could not be read. It may be encrypted or damaged")
    match = re.search(r"^Pages:\s+(\d+)\s*$", info.stdout, re.MULTILINE)
    page_count = int(match.group(1)) if match else 0
    if page_count < 1:
        raise InputError("PDF does not contain any pages")
    if page_number > page_count:
        raise InputError(f"Page {page_number} is outside this PDF, which has {page_count} pages")

    destination.parent.mkdir(parents=True, exist_ok=True)
    prefix = destination.with_suffix("")
    try:
        rendered = subprocess.run(
            [
                "pdftoppm", "-f", str(page_number), "-l", str(page_number), "-singlefile",
                "-scale-to", str(max_edge), "-png", str(source), str(prefix),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        destination.unlink(missing_ok=True)
        raise InputError("PDF page could not be converted to an image") from exc
    if rendered.returncode != 0 or not destination.is_file():
        destination.unlink(missing_ok=True)
        raise InputError("PDF page could not be converted to an image")
    return page_count
