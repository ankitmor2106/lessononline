import subprocess
from pathlib import Path

import pytest

from app.utils.errors import InputError
from app.utils.pdf import render_pdf_page


def test_pdf_page_is_scaled_and_rendered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "question.pdf"
    destination = tmp_path / "question-page.png"
    source.write_bytes(b"%PDF-1.7\n")
    calls: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[0] == "pdfinfo":
            return subprocess.CompletedProcess(command, 0, "Pages:           3\n", "")
        Path(command[-1] + ".png").write_bytes(b"\x89PNG\r\n\x1a\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert render_pdf_page(source, destination, 2) == 3
    assert destination.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert calls[1][calls[1].index("-scale-to") + 1] == "2160"
    assert calls[1][calls[1].index("-f") + 1] == "2"


def test_pdf_page_rejects_out_of_range_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "question.pdf"
    source.write_bytes(b"%PDF-1.7\n")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **_: subprocess.CompletedProcess(command, 0, "Pages: 2\n", ""),
    )
    with pytest.raises(InputError, match="has 2 pages"):
        render_pdf_page(source, tmp_path / "question-page.png", 3)


def test_pdf_page_rejects_non_pdf_content(tmp_path: Path) -> None:
    source = tmp_path / "not-a-pdf.pdf"
    source.write_bytes(b"not a PDF")
    with pytest.raises(InputError, match="not a valid PDF"):
        render_pdf_page(source, tmp_path / "question-page.png", 1)
