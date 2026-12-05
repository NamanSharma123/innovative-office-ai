"""TEST-OCR-ISO: a program folder from the parent replaces the worker's own search."""

from pathlib import Path

import pytest

from engine import ocr
from jobs.process_runner import JobFailed


def test_a_given_program_folder_is_used_without_searching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "find_tesseract", lambda: pytest.fail("searched although a folder was given"))
    params = {"program": str(tmp_path), "language": "nonsense", "image": str(tmp_path / "a.png")}
    with pytest.raises(JobFailed) as caught:
        ocr.recognize(params, tmp_path, lambda _: None)
    assert "language_unavailable" in str(vars(caught.value)) + str(caught.value)
