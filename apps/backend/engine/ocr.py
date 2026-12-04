"""Offline OCR of one image with an installed Tesseract. A foundation only: no screen or API offers it yet.

An image is untrusted input to a native parser. It runs in the limited job worker (memory, process count, time), which
limits damage but is NOT a sandbox, so user images stay closed off until the isolation gate that also holds back
opening documents is met. Printed text only; layout, tables and handwriting are not reconstructed.
"""

import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.trusted_path import is_protected_program
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_SIDE = 10_000
MAX_PIXELS = 40_000_000
MAX_TEXT = 200_000
TIMEOUT_SECONDS = 120
LANGUAGES = ("eng", "hin")
_PNG = b"\x89PNG\r\n\x1a\n"


def find_tesseract() -> Path | None:
    """The machine-wide installation only (never PATH), and only if ordinary users cannot change it."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion", 0, access) as key:
            program = Path(str(winreg.QueryValueEx(key, "ProgramFilesDir")[0])) / "Tesseract-OCR"
    except OSError:
        return None
    if not (program / "tesseract.exe").is_file() or not is_protected_program(program, ("tesseract.exe",)):
        return None
    return program


def installed_languages(program: Path) -> tuple[str, ...]:
    return tuple(name for name in LANGUAGES if (program / "tessdata" / f"{name}.traineddata").is_file())


def image_size(data: bytes) -> tuple[str, int, int]:
    """(suffix, width, height) from a PNG or JPEG header. Anything else is refused before Tesseract sees it."""
    if data.startswith(_PNG) and data[12:16] == b"IHDR" and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return ".png", width, height
    if data.startswith(b"\xff\xd8"):
        position = 2
        while position + 9 <= len(data) and data[position] == 0xFF:
            marker = data[position + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[position + 5 : position + 9])
                return ".jpg", width, height
            length = struct.unpack(">H", data[position + 2 : position + 4])[0]
            if length < 2:
                break
            position += 2 + length
    raise JobFailed("unsupported_image")


def recognize(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target. `params`: image (path), language."""
    language = str(params["language"])
    program = find_tesseract()
    if program is None:
        raise JobFailed("ocr_unavailable")
    if language not in installed_languages(program):
        raise JobFailed("language_unavailable")
    source = Path(str(params["image"]))
    with source.open("rb") as handle:
        data = handle.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise JobFailed("image_too_large")
    suffix, width, height = image_size(data)
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise JobFailed("image_too_large")
    # Tesseract reads exactly the bytes that were checked, under a fixed name.
    copy = workdir / f"input{suffix}"
    copy.write_bytes(data)
    report(20)
    try:
        done = subprocess.run(  # noqa: S603 - protected program, fixed arguments, our own file names
            [str(program / "tesseract.exe"), str(copy), "stdout", "-l", language],
            capture_output=True, timeout=TIMEOUT_SECONDS, check=False, stdin=subprocess.DEVNULL, cwd=workdir,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise JobFailed("timeout") from error
    if done.returncode != 0:
        raise JobFailed("ocr_failed")
    report(90)
    text = done.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    return {"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT, "language": language}


KIND = JobKind(name="ocr_image", timeout_seconds=TIMEOUT_SECONDS + 30, target="engine.ocr:recognize", process_limit=4)


def recognize_file(image: Path, language: str, temp_root: Path, stop: threading.Event | None = None) -> dict[str, Any]:
    """Runs `recognize` in a limited worker. For application-controlled files only (see the module note)."""
    job_id = uuid.uuid4().hex
    try:
        return run_process_job(
            KIND, job_id, {"image": str(image), "language": language}, temp_root, stop or threading.Event(),
            time.monotonic() + KIND.timeout_seconds, lambda _: None,
        )
    finally:
        shutil.rmtree(temp_root / f"job-{job_id}", ignore_errors=True)
