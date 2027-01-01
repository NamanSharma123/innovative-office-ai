"""Exercise synthetic scans via the same protected service the desktop uses on macOS and Linux."""
import threading
import uuid
from pathlib import Path
from typing import Any

from engine.ocr_service import OcrService
from jobs.registry import JobContext


def recognize_file(image: Path, language: str, temp_root: Path, stop: threading.Event | None = None,
                   **options: object) -> dict[str, Any]:
    service = OcrService(temp_root, temp_root / "empty-languages")
    params = {"image": str(image), "language": language, "columns": False, **options}
    job = JobContext(uuid.uuid4().hex, params, stop or threading.Event(), lambda: False, lambda _: None)
    handler = service.job_kind().handler
    assert handler is not None
    handler(job)
    result = service.result(job.job_id)
    assert result is not None
    return result
