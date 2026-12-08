"""Installing, repairing and removing the editor's firewall rules, with the administrator consent Windows asks for.

The application itself never runs elevated. It starts one PowerShell with the "runas" verb, so Windows shows its own
consent (or administrator password) prompt; without consent nothing happens.

What that elevated process runs is fixed:
- the product's firewall script, only if its SHA-256 is the one below, passed in memory (no file is read by the elevated
  process, so it cannot be swapped between the check and the run);
- with only the system's PowerShell modules on the module path, so a module in the user's Documents cannot be loaded
  as administrator;
- with an action from a fixed list and the LibreOffice folder the application itself detected.
Whoever can already change the application's own files is outside this protection (a per-user install can be changed by
that user): that needs a signed, machine-wide installation.

Success is never taken from the elevated process alone: the ordinary read-only check must then report "protected".
"""

import base64
import hashlib
import sys
from collections.abc import Callable
from pathlib import Path

from engine.detect import Engine
from engine.netguard import NetworkGuard, required_programs, system_directory
from engine.ocr import application_folder
from jobs.manager import JobManager
from jobs.models import Job
from jobs.registry import JobContext, JobFailed, JobKind

SETUP_KIND = "protection_setup"
ACTIONS = {"install": "Install", "remove": "Remove"}
SCRIPT_SHA256 = "cfaeb6dbea5763d5bd9992ff6723450273984b55797d39052ed611c8a8b8b2de"
TIMEOUT_SECONDS = 600
# Exit codes of the script, and the Windows error for a refused consent prompt.
_FAILURES = {11: "protection_folder_invalid", 12: "protection_not_verified", 14: "protection_command_failed"}
CONSENT_DECLINED = 1223

# Takes the program and its argument string; returns the exit code.
Runner = Callable[[str, str], int]


def script_path() -> Path:
    packaged = application_folder()
    if packaged is not None:
        return packaged / "security" / "IoaiEngineFirewall.ps1"
    return Path(__file__).resolve().parents[3] / "scripts" / "security" / "firewall" / "IoaiEngineFirewall.ps1"


def powershell_command(script: bytes, action: str, program_directory: Path) -> str:
    """The argument string for powershell.exe. Raises ValueError for a script or an action that is not ours."""
    if hashlib.sha256(script).hexdigest() != SCRIPT_SHA256:
        raise ValueError("the firewall script is not the one shipped with this version")
    text = script.decode("utf-8")
    body = text[text.index("#>") + 2:]  # without the help comment, to stay within the command-line limit
    # PowerShell also treats typographic quotes as string delimiters, so every one of them is doubled.
    folder = str(program_directory)
    for quote in ("'", "‘", "’", "‚", "‛"):
        folder = folder.replace(quote, quote * 2)
    command = (
        "$env:PSModulePath = [Environment]::SystemDirectory + '\\WindowsPowerShell\\v1.0\\Modules'\n"
        f"& {{ {body}\n}} -Action {ACTIONS[action]} -ProgramDir '{folder}' -Apply\n"
        "exit $LASTEXITCODE\n"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    return f"-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand {encoded}"


def run_elevated(program: str, arguments: str) -> int:
    """ShellExecuteEx with the "runas" verb: Windows asks the person at the screen before anything runs."""
    if sys.platform != "win32":
        raise OSError("only implemented for Windows")
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        ]

    keep_process = 0x00000040
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    info = Info(cbSize=ctypes.sizeof(Info), fMask=keep_process, lpVerb="runas", lpFile=program,
                lpParameters=arguments, nShow=0)
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if not error:
            raise OSError("Windows did not start the setup")
        return error
    try:
        if kernel.WaitForSingleObject(info.hProcess, TIMEOUT_SECONDS * 1000) != 0:
            raise TimeoutError("the elevated setup did not finish")
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
            raise OSError("the result of the elevated setup is unknown")
        return int(code.value)
    finally:
        kernel.CloseHandle(info.hProcess)


class ProtectionSetup:
    def __init__(self, engine: Engine, guard: NetworkGuard, runner: Runner = run_elevated) -> None:
        self.engine = engine
        self.guard = guard
        self._runner = runner

    def available(self) -> bool:
        """Only on Windows, with a LibreOffice the application is willing to use."""
        return sys.platform == "win32" and self.engine.state == "available" and self.engine.program is not None

    def program_count(self) -> int:
        return len(required_programs(self.engine.program)) if self.engine.program is not None else 0

    def submit(self, manager: JobManager, action: str) -> Job:
        """Raises QueueFull."""
        return manager.submit(SETUP_KIND, {"action": action})

    def job_kind(self) -> JobKind:
        def handler(context: JobContext) -> dict[str, str]:
            action = context.params["action"]
            if action not in ACTIONS or not self.available() or self.engine.program is None:
                raise JobFailed("protection_unavailable")
            context.check()
            try:
                arguments = powershell_command(script_path().read_bytes(), action, self.engine.program)
            except (OSError, ValueError) as error:
                raise JobFailed("protection_script_changed") from error
            system = Path(system_directory()) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            try:
                code = self._runner(str(system), arguments)
            except TimeoutError as error:
                raise JobFailed("protection_unfinished") from error
            except OSError as error:
                raise JobFailed("protection_command_failed") from error
            if code == CONSENT_DECLINED:
                raise JobFailed("consent_declined")
            if code != 0:
                raise JobFailed(_FAILURES.get(code, "protection_command_failed"))
            state = self.guard.status(refresh=True).state
            if action == "install" and state != "protected":
                raise JobFailed("protection_not_verified")
            if action == "remove" and state != "missing":
                raise JobFailed("protection_not_removed")
            return {"state": state}

        # Longer than the wait for the elevated process, which also covers the time the consent prompt is open.
        return JobKind(name=SETUP_KIND, timeout_seconds=TIMEOUT_SECONDS * 2, handler=handler, resumable=False)
