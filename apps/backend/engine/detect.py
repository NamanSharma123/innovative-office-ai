"""Finds the LibreOffice to use and checks that its version is one this build was tested with.

The packaged product uses only its own copy (`Program Files/Innovative Office AI/LibreOffice`), so that its firewall
rules and settings touch no LibreOffice the user installed. Run from source, a system installation is used if there is
no product copy. Only the machine-wide registry and Program Files are consulted: never PATH or the working directory.
"""

import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from core.trusted_path import is_protected_program

# Only releases that passed the engine and security tests. Others are reported as unsupported.
TESTED_RELEASES = frozenset({(26, 8, 3)})
_PROGRAM_FILES_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
_REGISTRY_KEY = r"SOFTWARE\LibreOffice\UNO\InstallPath"
# Where the engine package installs the product's own copy, below Program Files.
PRODUCT_ENGINE = ("Innovative Office AI", "LibreOffice", "program")


@dataclass(frozen=True)
class Engine:
    state: str  # "available", "missing", "unsupported" or "untrusted"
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

    access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    # The machine registry, not the PROGRAMFILES variable, which the current user controls.
    program_files: Path | None = None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _PROGRAM_FILES_KEY, 0, access) as key:
            program_files = Path(str(winreg.QueryValueEx(key, "ProgramFilesDir")[0]))
    except OSError:
        pass
    candidates = [program_files.joinpath(*PRODUCT_ENGINE)] if program_files else []
    if getattr(sys, "frozen", False):
        return candidates
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _REGISTRY_KEY, 0, access) as key:
            candidates.append(Path(str(winreg.QueryValue(key, None))))
    except OSError:
        pass
    if program_files:
        candidates.append(program_files / "LibreOffice" / "program")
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
        if number[:3] in TESTED_RELEASES:
            # Code from this folder runs as the user: ordinary accounts must not be able to change it.
            if not is_protected_program(program, ("soffice.exe", "soffice.bin", "python.exe")):
                return Engine("untrusted", text, program)
            return Engine("available", text, program)
        unsupported = unsupported or Engine("unsupported", text, program)
    return unsupported or Engine("missing")
