"""Finds an installed LibreOffice and checks that its version is one this build was tested with.

Only the machine-wide registry key and Program Files are consulted: never PATH or the working directory.
"""

import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# Tested: 26.8.3. Other releases are reported as unsupported until they pass the engine tests.
SUPPORTED_SERIES = (26, 8)
_REGISTRY_KEY = r"SOFTWARE\LibreOffice\UNO\InstallPath"


@dataclass(frozen=True)
class Engine:
    state: str  # "available", "missing" or "unsupported"
    version: str | None = None
    program: Path | None = None

    @property
    def soffice(self) -> Path:
        if self.program is None:
            raise RuntimeError("no engine")
        return self.program / "soffice.exe"

    @property
    def python(self) -> Path:
        """LibreOffice's own interpreter: the only supported way to import its `uno` module."""
        if self.program is None:
            raise RuntimeError("no engine")
        return self.program / "python.exe"


def installation_candidates() -> list[Path]:
    if sys.platform != "win32":
        return []
    import winreg

    candidates: list[Path] = []
    try:
        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _REGISTRY_KEY, 0, access) as key:
            candidates.append(Path(str(winreg.QueryValue(key, None))))
    except OSError:
        pass
    program_files = os.environ.get("PROGRAMFILES")
    if program_files:
        candidates.append(Path(program_files) / "LibreOffice" / "program")
    return candidates


def file_version(path: Path) -> tuple[int, int, int, int] | None:
    """The version resource of a Windows program file, without running it."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    version = ctypes.WinDLL("version")
    size = version.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    data = ctypes.create_string_buffer(size)
    pointer = ctypes.c_void_p()
    length = wintypes.UINT()
    if not version.GetFileVersionInfoW(str(path), 0, size, data) or not version.VerQueryValueW(
        data, "\\", ctypes.byref(pointer), ctypes.byref(length)
    ):
        return None
    fields = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 4)).contents
    high, low = fields[2], fields[3]
    return high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF


def detect(candidates: Iterable[Path] | None = None) -> Engine:
    unsupported: Engine | None = None
    for program in installation_candidates() if candidates is None else candidates:
        if not program.is_absolute() or not all((program / name).is_file() for name in ("soffice.exe", "python.exe")):
            continue
        number = file_version(program / "soffice.exe")
        if number is None:
            unsupported = unsupported or Engine("unsupported", None, program)
            continue
        text = ".".join(str(part) for part in number)
        if number[0] == SUPPORTED_SERIES[0] and number[1] >= SUPPORTED_SERIES[1]:
            return Engine("available", text, program)
        unsupported = unsupported or Engine("unsupported", text, program)
    return unsupported or Engine("missing")
