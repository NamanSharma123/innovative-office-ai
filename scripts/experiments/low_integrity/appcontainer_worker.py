"""EXPERIMENT ONLY (ADR 0005). Not product code, never packaged, not a verified sandbox.

  python scripts/experiments/low_integrity/appcontainer_worker.py [report-folder]

Can the PDF and recognition workers run inside a Windows AppContainer, and what can a process there reach? The
normal-token control runs first. Only new synthetic folders are used. Creates one per-user AppContainer profile and
deletes it. Network probes go to a listener on 127.0.0.1 and to 192.0.2.1 (a reserved, unrouted test address).
"""

import ctypes
import json
import msvcrt
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests"), str(ROOT / "scripts/qa")]

import personal_guard  # noqa: E402

personal_guard.install()

import psutil  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.ocr import find_tesseract  # noqa: E402
from ioai_launcher.process_group import ProcessGroup  # noqa: E402
from jobs.process_runner import clean_environment  # noqa: E402

PROFILE = "InnovativeOfficeAI.experiment." + uuid.uuid4().hex[:12]
EXTENDED_STARTUPINFO_PRESENT, CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT = 0x00080000, 0x4, 0x400
CREATE_NO_WINDOW, STARTF_USESTDHANDLES = 0x08000000, 0x100
ATTRIBUTE_SECURITY_CAPABILITIES, ATTRIBUTE_HANDLE_LIST = 0x00020009, 0x00020002
ATTRIBUTE_CHILD_PROCESS_POLICY, CHILD_PROCESS_RESTRICTED = 0x0002000E, 1

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
userenv = ctypes.WinDLL("userenv", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)


class SecurityCapabilities(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("capabilities", ctypes.c_void_p), ("count", wintypes.DWORD),
                ("reserved", wintypes.DWORD)]


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD), ("x_size", wintypes.DWORD),
        ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD), ("y_chars", wintypes.DWORD),
        ("fill", wintypes.DWORD), ("flags", wintypes.DWORD), ("show", wintypes.WORD), ("size2", wintypes.WORD),
        ("bytes2", ctypes.c_void_p), ("stdin", wintypes.HANDLE), ("stdout", wintypes.HANDLE),
        ("stderr", wintypes.HANDLE),
    ]


class StartupInfoEx(ctypes.Structure):
    _fields_ = [("info", StartupInfo), ("attributes", ctypes.c_void_p)]


class ProcessInformation(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("pid", wintypes.DWORD),
                ("tid", wintypes.DWORD)]


def check(ok: object) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def create_profile() -> tuple[ctypes.c_void_p, str]:
    userenv.CreateAppContainerProfile.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    userenv.CreateAppContainerProfile.restype = ctypes.c_long
    sid = ctypes.c_void_p()
    result = userenv.CreateAppContainerProfile(PROFILE, PROFILE, PROFILE, None, 0, ctypes.byref(sid))
    if result != 0:
        raise OSError(f"CreateAppContainerProfile 0x{result & 0xFFFFFFFF:08X}")
    text = wintypes.LPWSTR()
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    check(advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)))
    return sid, str(text.value)


def grant(path: Path, sid: str, rights: str) -> None:
    subprocess.run(  # noqa: S603 - fixed program, folders this experiment created
        [r"C:\Windows\System32\icacls.exe", str(path), "/grant", f"*{sid}:(OI)(CI){rights}"], check=True,
        capture_output=True,
    )


def run(
    sid: ctypes.c_void_p | None, command: list[str], environment: dict[str, str], work: Path, request: str,
    no_children: bool = False,
) -> tuple[str | None, str]:
    """In an AppContainer if `sid` is given, otherwise the normal-token control. Same job limits for both."""
    stdin_path, stdout_path = work / "stdin.txt", work / "stdout.txt"
    stdin_path.write_text(request + "\n", encoding="utf-8")
    with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, ProcessGroup(1 << 30, 4) as group:
        handles = (wintypes.HANDLE * 2)(*(msvcrt.get_osfhandle(s.fileno()) for s in (stdin, stdout)))
        for handle in handles:
            check(kernel32.SetHandleInformation(wintypes.HANDLE(handle), 1, 1))
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 3, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        check(kernel32.InitializeProcThreadAttributeList(attributes, 3, 0, ctypes.byref(size)))
        kernel32.UpdateProcThreadAttribute.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        # Only the two stream handles are inherited.
        check(kernel32.UpdateProcThreadAttribute(
            attributes, 0, ATTRIBUTE_HANDLE_LIST, ctypes.byref(handles), ctypes.sizeof(handles), None, None
        ))
        capabilities = SecurityCapabilities(sid, None, 0, 0)
        if sid is not None:
            check(kernel32.UpdateProcThreadAttribute(
                attributes, 0, ATTRIBUTE_SECURITY_CAPABILITIES, ctypes.byref(capabilities),
                ctypes.sizeof(capabilities), None, None,
            ))
        policy = wintypes.DWORD(CHILD_PROCESS_RESTRICTED)
        if no_children:
            check(kernel32.UpdateProcThreadAttribute(
                attributes, 0, ATTRIBUTE_CHILD_PROCESS_POLICY, ctypes.byref(policy), ctypes.sizeof(policy), None, None,
            ))
        startup = StartupInfoEx()
        startup.info.cb = ctypes.sizeof(startup)
        startup.info.flags = STARTF_USESTDHANDLES
        startup.info.stdin, startup.info.stdout, startup.info.stderr = handles[0], handles[1], handles[1]
        startup.attributes = ctypes.cast(attributes, ctypes.c_void_p)
        info = ProcessInformation()
        block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(environment.items())) + "\0")
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT
        # A hidden console is itself a process: without children the worker is detached (0x8) instead.
        flags |= 0x8 if no_children else CREATE_NO_WINDOW
        created = kernel32.CreateProcessW(
            command[0], line, None, None, True, flags, block, str(work), ctypes.byref(startup), ctypes.byref(info)
        )
        if not created:
            return None, f"CreateProcess failed: {ctypes.get_last_error()}"
        group._kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        check(group._kernel32.AssignProcessToJobObject(group._handle, info.process))
        psutil.Process(info.pid).resume()
        code = None
        if kernel32.WaitForSingleObject(wintypes.HANDLE(info.process), 60_000) == 0:
            value = wintypes.DWORD()
            check(kernel32.GetExitCodeProcess(wintypes.HANDLE(info.process), ctypes.byref(value)))
            code = f"0x{value.value:X}"
        for handle in (info.thread, info.process):
            kernel32.CloseHandle(wintypes.HANDLE(handle))
    return code, stdout_path.read_text(encoding="utf-8", errors="replace")[-1500:]


PROBE = """
import json, os, socket, subprocess, sys
asked = json.loads(sys.stdin.readline())
result = {}
for name, folder in asked["folders"].items():
    outcome = ""
    for mark, call in (
        ("r", lambda: open(os.path.join(folder, "canary.txt"), "rb").read()),
        ("l", lambda: os.listdir(folder)),
        ("w", lambda: open(os.path.join(folder, "written.txt"), "wb").write(b"x")),
    ):
        try:
            call(); outcome += mark
        except OSError:
            outcome += "-"
    result[name] = outcome
for name, address in (("loopback", ("127.0.0.1", asked["port"])), ("outside", ("192.0.2.1", 80))):
    try:
        socket.create_connection(address, timeout=3).close(); result[name] = "connected"
    except OSError as error:
        result[name] = f"refused {getattr(error, 'winerror', None) or type(error).__name__}"
try:
    done = subprocess.run([r"C:\\Windows\\System32\\cmd.exe", "/c", "echo child"], capture_output=True, timeout=10)
    result["start_child"] = f"started, exit {done.returncode}"
except OSError as error:
    result["start_child"] = f"refused {error.winerror}"
try:
    handle = __import__("ctypes").windll.kernel32.OpenProcess(0x0010 | 0x0400, False, asked["parent"])
    result["read_parent_memory"] = "opened" if handle else "refused"
except OSError:
    result["read_parent_memory"] = "refused"
print(json.dumps(result))
"""


def main() -> int:
    import os

    import pypdf
    from PIL import Image, ImageDraw, ImageFont

    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "reports" / "appcontainer").resolve()
    out.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []

    def folder(parent: Path | None) -> Path:
        path = (parent or Path(tempfile.gettempdir())) / f"ioai-ac-{uuid.uuid4().hex}"
        path.mkdir()
        made.append(path)
        return path

    results: dict[str, object] = {}
    sid, sid_text = create_profile()
    listener = socket.create_server(("127.0.0.1", 0))
    try:
        canaries = {
            "user_private": ensure_private_directory(folder(None) / "private"),
            "d_drive_folder": folder(Path(ROOT.anchor)),
            "users_public": folder(Path(r"C:\Users\Public")),
        }
        for path in canaries.values():
            (path / "canary.txt").write_bytes(b"canary")

        # The program files, copied to folders this container is granted, as an installed copy could be.
        runtime = ensure_private_directory(folder(None) / "python")
        shutil.copytree(
            sys.base_prefix, runtime, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("site-packages", "__pycache__", "Doc", "include", "tcl", "Scripts", "test"),
        )
        libraries = ensure_private_directory(folder(None) / "libraries")
        site = Path(sys.prefix) / "Lib" / "site-packages"
        for entry in site.iterdir():
            if entry.name.lower().startswith(("pypdf", "pil", "pillow", "psutil")) and entry.is_dir():
                shutil.copytree(entry, libraries / entry.name, ignore=shutil.ignore_patterns("__pycache__", "tests"))
        code = ensure_private_directory(folder(None) / "code")
        for name in ("jobs", "engine", "core"):
            shutil.copytree(ROOT / "apps/backend" / name, code / name, ignore=shutil.ignore_patterns("__pycache__"))
        for path in (runtime, libraries, code):
            grant(path, sid_text, "(RX)")
        work = ensure_private_directory(folder(None) / "work")
        grant(work, sid_text, "(M)")

        environment = clean_environment(work)
        environment["PYTHONPATH"] = f"{code};{libraries}"
        # Windows gives an AppContainer its own folder for these; the profile needs them to be set.
        environment["LOCALAPPDATA"] = os.environ["LOCALAPPDATA"]
        python = str(runtime / "python.exe")
        asked = json.dumps({"folders": {k: str(v) for k, v in canaries.items()},
                            "port": listener.getsockname()[1], "parent": os.getpid()})
        for label, container in (("control", None), ("appcontainer", sid)):
            exit_code, output = run(container, [python, "-s", "-P", "-B", "-c", PROBE], environment, work, asked)
            lines = output.strip().splitlines()
            results[f"probe_{label}"] = (
                json.loads(lines[-1]) if exit_code == "0x0" and lines else {"exit": exit_code, "output": output}
            )
            for path in canaries.values():
                (path / "written.txt").unlink(missing_ok=True)

        exit_code, output = run(
            sid, [python, "-s", "-P", "-B", "-c", PROBE], environment, work, asked, no_children=True
        )
        lines = output.strip().splitlines()
        results["probe_appcontainer_no_children"] = (
            json.loads(lines[-1]) if exit_code == "0x0" and lines else {"exit": exit_code, "output": output}
        )

        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=200, height=100)
        with (work / "in.pdf").open("wb") as handle:
            writer.write(handle)
        image = Image.new("L", (900, 200), 255)
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 48)
        ImageDraw.Draw(image).text((40, 60), "Container check", font=font, fill=0)
        image.save(work / "in.png")
        program = find_tesseract()

        def job(target: str, params: dict[str, object]) -> str:
            return json.dumps({"target": target, "params": params, "workdir": str(work)})

        pdf = {"inputs": [str(work / "in.pdf")], "staging": str(work)}
        jobs = {
            "pdf_info": (job("engine.pdf:run", {**pdf, "operation": "info", "options": {}}), '"pages": 1'),
            "pdf_render": (job("engine.pdf:run", {**pdf, "operation": "preview", "options": {"page": 1}}), '"page": 1'),
            "recognition": (job("engine.ocr:recognize", {"image": str(work / "in.png"), "language": "eng"}),
                            "Container check"),
        }
        results["tesseract"] = str(program)
        # The parent checks the Tesseract folder and hands it over.
        jobs["recognition_given_program"] = (job("engine.ocr:recognize", {
            "image": str(work / "in.png"), "language": "eng", "program": str(program),
        }), "Container check")
        for name, (request, expected) in jobs.items():
            for label, container in (("control", None), ("appcontainer", sid)):
                (work / "page.png").unlink(missing_ok=True)
                shutil.rmtree(work / "tessdata", ignore_errors=True)
                exit_code, output = run(
                    container, [python, "-s", "-P", "-B", "-m", "jobs.worker_main"], environment, work, request
                )
                results[f"{name}_{label}"] = {"exit": exit_code, "worked": expected in output, "output": output[-600:]}
        for name in ("pdf_info", "pdf_render"):
            (work / "page.png").unlink(missing_ok=True)
            request, expected = jobs[name]
            exit_code, output = run(
                sid, [python, "-s", "-P", "-B", "-m", "jobs.worker_main"], environment, work, request, no_children=True
            )
            results[f"{name}_no_children"] = {"exit": exit_code, "worked": expected in output, "output": output[-600:]}
        # Tesseract itself, started directly: the product's own location check does not run inside the container.
        if program is not None:
            request = [str(program / "tesseract.exe"), str(work / "in.png"), "stdout", "-l", "eng"]
            for label, container in (("control", None), ("appcontainer", sid)):
                exit_code, output = run(container, request, environment, work, "")
                results[f"tesseract_direct_{label}"] = {
                    "exit": exit_code, "worked": "Container check" in output, "output": output[-400:],
                }
    finally:
        listener.close()
        for path in made:
            shutil.rmtree(path, ignore_errors=True)
        results["folders_removed"] = not any(path.exists() for path in made)
        results["profile_deleted"] = userenv.DeleteAppContainerProfile(PROFILE) == 0
    (out / "appcontainer-worker.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    for key, value in results.items():
        if isinstance(value, dict) and "worked" in value:
            print(key, value["exit"], value["worked"], "" if value["worked"] else value["output"][-400:])
        else:
            print(key, value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
