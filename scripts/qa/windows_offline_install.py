"""Installs the offline setup folder on a throwaway Windows computer, uses it, repairs, upgrades and removes it.

    python scripts/qa/windows_offline_install.py <setup folder> <folder for pictures>

Hosted test computers only: it adds firewall rules that keep the setup, the program and its window off every network.
The computer itself stays connected and has developer tools, so this is not a test on a clean computer; the setup and
the program get an environment that does not name those tools. Generated files only.
"""

import ctypes
import dataclasses
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("scripts/packaging", "apps/backend", "apps/desktop")]

TITLE = "Innovative Office AI (Preview)"
KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{TITLE}"
SETUP = "InnovativeOfficeAI-Setup.exe"
# What a person chose before an upgrade: none of it is the default.
CHOICES = {"theme": "dark", "retention_hours": 48, "low_disk_gb": 3, "ribbon_compact": True}
failures = 0


def check(name: str, passed: bool, detail: object = "") -> bool:
    global failures
    failures += not passed
    print(f"{'PASS' if passed else 'FAIL'} {name}" + ("" if passed else f": {str(detail)[-1500:]}"), flush=True)
    return passed


def system(name: str) -> Path:
    return Path(os.environ["SYSTEMROOT"]) / "System32" / name


def plain_environment() -> dict[str, str]:
    """What a person without developer tools has: no Python, Git or Node.js can be found by name."""
    keep = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "USERNAME", "TEMP", "TMP",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMSPEC", "NUMBER_OF_PROCESSORS", "OS",
            "PROCESSOR_ARCHITECTURE", "HOMEDRIVE", "HOMEPATH", "PUBLIC", "COMPUTERNAME",
            "PATHEXT")  # every Windows has it; without it PowerShell does not run its own tools
    return {**{name: os.environ[name] for name in keep if name in os.environ},
            "PATH": f"{system('')};{os.environ['SYSTEMROOT']}"}


def powershell(text: str, **variables: str) -> str:
    shell = system("WindowsPowerShell/v1.0/powershell.exe")
    return subprocess.run(  # noqa: S603 - fixed tool; values travel in variables
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", f"$ErrorActionPreference='Stop'; {text}"],
        env={**plain_environment(), "PSModulePath": str(shell.parent / "Modules"), **variables},
        capture_output=True, text=True, timeout=180, check=True).stdout.strip()


CONNECT = ("$c = New-Object Net.Sockets.TcpClient; try { $c.Connect('github.com', 443); 'open' } "
           "catch { 'closed' } finally { $c.Close() }")


def cut_off(programs: list[Path]) -> None:
    """The control comes first: without the rule the same program must reach the internet."""
    before = powershell(CONNECT)
    for program in programs:
        powershell("New-NetFirewallRule -DisplayName $env:RULE -Direction Outbound -Action Block -Program $env:EXE"
                   " -Profile Any | Out-Null", RULE=f"ioai-test {uuid.uuid4().hex}", EXE=str(program))
    powershell("Set-NetFirewallProfile -All -Enabled True")
    after = powershell(CONNECT)
    check("the firewall rules work (open before, closed after)", (before, after) == ("open", "closed"),
          (before, after))


def install(kit: Path, *options: str) -> subprocess.CompletedProcess[str]:
    started = time.monotonic()
    done = subprocess.run([str(kit / SETUP), "--quiet", *options], env=plain_environment(),  # noqa: S603
                          capture_output=True, text=True, errors="replace", timeout=1500, check=False)
    print(f"   setup: code {done.returncode}, {time.monotonic() - started:.0f} seconds", flush=True)
    return done


def links() -> dict[str, tuple[str, str]]:
    """Where the two shortcuts point, as Windows itself reads them."""
    found = json.loads(powershell(
        "$r = @{}; foreach ($p in 'Programs','DesktopDirectory') {"
        " $f = Join-Path ([Environment]::GetFolderPath($p)) ($env:TITLE + '.lnk');"
        " if (Test-Path -LiteralPath $f) { $s = (New-Object -ComObject WScript.Shell).CreateShortcut($f);"
        " $r[$p] = @($s.TargetPath, $s.Arguments) } }; ConvertTo-Json $r -Compress", TITLE=TITLE) or "{}")
    return {place: (value[0], value[1]) for place, value in found.items()}


def entry() -> dict[str, Any]:
    import winreg as registry

    reg: Any = registry
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, KEY) as key:
            return {name: value for name, value, _ in
                    (reg.EnumValue(key, index) for index in range(reg.QueryInfoKey(key)[1]))}
    except FileNotFoundError:
        return {}


def changed(kit: Path, target: Path) -> list[str]:
    from windows_setup import sha256

    lines = (kit / "package/SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    return [name for digest, name in (line.split("  ", 1) for line in lines)
            if not (target / name).is_file() or sha256(target / name) != digest]


def started(target: Path, data: Path, label: str) -> None:
    done = subprocess.run(  # noqa: S603 - the program under test
        [str(target / "app/InnovativeOfficeAI.exe"), "--check", "--isolation", "--data-dir", str(data)],
        env=plain_environment(), capture_output=True, text=True, timeout=180, check=False)
    try:
        state = json.loads(done.stdout)
    except ValueError:
        state = {}
    check(f"{label}: starts and stops, with PDF and picture files closed in", done.returncode == 0
          and state.get("ready") is True and state.get("clean_shutdown") is True and state.get("debug") is False
          and state.get("parser_isolation") == {"pdf": True, "ocr": True}, done.stdout + done.stderr)
    print("  ", done.stdout.strip()[:500])


def tools(target: Path, work: Path) -> None:
    """The product's own services with the installed program as their worker, each in its container."""
    import django
    from PIL import Image, ImageDraw, ImageFont
    from pypdf import PdfWriter

    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    django.setup()
    from core.private_dirs import ensure_private_directory
    from engine import mac_documents as office
    from engine import ocr_service, pdf_service, translate_service
    from jobs.process_runner import run_process_job

    inside = target / "app/_internal"
    real = sys.executable
    sys.executable = str(target / "app/InnovativeOfficeAI.exe")
    vars(sys).update(frozen=True, _MEIPASS=str(inside))
    try:
        jobs = ensure_private_directory(work / "jobs")

        def staging(name: str) -> Path:
            return ensure_private_directory(work / f"out-{name}")

        def attempt(name: str, action: Any) -> None:
            try:
                good, detail = action()
            except Exception as error:
                good, detail = False, f"{type(error).__name__}: {error} {getattr(error, 'code', '')}"
            check(name, good, detail)

        def deadline() -> float:
            return time.monotonic() + 240

        def pdf() -> tuple[bool, object]:
            writer = PdfWriter()
            writer.add_blank_page(200, 100)
            writer.write(work / "in.pdf")
            out = staging("pdf")
            result = pdf_service.PdfService(jobs)._worker(uuid.uuid4().hex, {
                "operation": "preview", "inputs": [str(work / "in.pdf")], "staging": str(out),
                "options": {"page": 1}}, threading.Event(), 240, lambda _: None)
            return (out / "page.png").is_file(), result

        def picture() -> tuple[bool, object]:
            image = Image.new("L", (1100, 220), 255)
            font = ImageFont.truetype(str(Path(os.environ["SYSTEMROOT"]) / "Fonts/arial.ttf"), 48)
            ImageDraw.Draw(image).text((50, 70), "The office is open on Monday.", font=font, fill=0)
            image.save(work / "in.png")
            out = staging("ocr")
            ocr_service.OcrService(jobs, inside / "language-data")._worker(
                ocr_service._WORKER, uuid.uuid4().hex,
                {"image": str(work / "in.png"), "language": "hin+eng", "language_dir": str(inside / "language-data"),
                 "staging": str(out)}, threading.Event(), 240, lambda _: None)
            text = (out / "result.json").read_text(encoding="utf-8")
            return "office is open" in text, text

        def translation(direction: str, text: str) -> tuple[bool, object]:
            out = staging(direction)

            def work(kind: Any) -> None:
                run_process_job(kind, uuid.uuid4().hex, {
                    "models": str(inside / "translation-models"), "direction": direction, "text": text,
                    "staging": str(out)}, jobs, threading.Event(), deadline(), lambda _: None)

            try:
                work(translate_service._WORKER)
            except Exception:
                # Still a failure. The same work with four times the memory tells a limit from a missing part.
                try:
                    work(dataclasses.replace(translate_service._WORKER, memory_limit_bytes=4 * 1024 ** 3))
                    print("   with 4 GB of memory it works, on", platform.processor(), flush=True)
                except Exception as error:
                    print("   with 4 GB of memory:", getattr(error, "code", type(error).__name__), "on",
                          platform.processor(), flush=True)
                raise
            found = json.loads((out / "result.json").read_text(encoding="utf-8"))["text"]
            good = "office" in found.lower() if direction == "hi-en" else any(
                "\u0900" <= letter <= "\u097f" for letter in found)
            return good, found

        def document(kind: str) -> tuple[bool, object]:
            pages = office.render(kind, "Title\nReport\nहिन्दी", pdf=True)
            return pages[0].startswith(b"%PDF-"), pages[0][:20]

        attempt("installed PDF tool draws a page", pdf)
        attempt("installed recognition reads a picture with Hindi and English", picture)
        attempt("installed translation en-hi", lambda: translation("en-hi", "The office is open."))
        attempt("installed translation hi-en", lambda: translation("hi-en", "कार्यालय खुला है।"))
        check("the package holds the office engine", office.available(), office.paths())
        for kind in office.KINDS:
            attempt(f"installed {kind} exports a document", lambda kind=kind: document(kind))
    finally:
        sys.executable = real
        del vars(sys)["frozen"], vars(sys)["_MEIPASS"]


def icon(program: Path, work: Path) -> None:
    """The program file carries the application's own icon in every size. A shortcut shows its program's icon."""
    import make_icon

    own = work / "expected.ico"
    make_icon.write(own)
    content, pictures = own.read_bytes(), []
    for number in range(int.from_bytes(content[4:6], "little")):
        size, start = struct.unpack_from("<II", content, 6 + 16 * number + 8)
        pictures.append(content[start:start + size])
    held = program.read_bytes()
    check("the program carries the application's icon in every size",
          len(pictures) == len(make_icon.SIZES) and all(picture in held for picture in pictures),
          [picture in held for picture in pictures])


def window(link: tuple[str, str], pictures: Path) -> None:
    """Opens the program exactly as its Start menu entry does, and closes it as a person does."""
    from PIL import ImageGrab

    user: Any = ctypes.windll.user32  # type: ignore[attr-defined, unused-ignore]
    user.FindWindowW.restype = ctypes.c_void_p
    user.PostMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    running = subprocess.Popen(f'"{link[0]}" {link[1]}', env=plain_environment())  # noqa: S603 - the shortcut's command
    handle, end = None, time.monotonic() + 90
    while not handle and running.poll() is None and time.monotonic() < end:
        handle = user.FindWindowW(None, "Innovative Office AI")
        time.sleep(0.5)
    time.sleep(15)
    ImageGrab.grab().save(pictures / "installed-window.png")
    check("the installed window opens from its shortcut", bool(handle) and running.poll() is None, running.poll())
    if handle:
        user.PostMessageW(handle, 0x0010, 0, 0)
    try:
        code: int | None = running.wait(60)
    except subprocess.TimeoutExpired:
        running.kill()
        code = None
    check("the installed window closes", code == 0, code)


def newer(kit: Path, work: Path) -> Path:
    """The same program under a higher version, with a setup program of its own."""
    import desktop_preview
    import windows_kit
    from windows_setup import sha256

    package = work / "package"
    shutil.copytree(kit / "package", package)
    version = (package / "VERSION.txt").read_text(encoding="ascii").strip()
    (package / "VERSION.txt").write_text(version + ".1\n", encoding="ascii")
    (package / "SHA256SUMS.txt").unlink()
    (package / "SHA256SUMS.txt").write_text("".join(
        f"{sha256(item)}  {item.relative_to(package).as_posix()}\n" for item in sorted(package.rglob("*"))
        if item.is_file()), encoding="utf-8", newline="\n")
    return windows_kit.make(package, work, desktop_preview.windows_icon(work))


def main() -> int:
    if sys.platform != "win32" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Only on a throwaway hosted Windows computer: it changes the firewall and installs a program.")
    kit, pictures = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve()
    pictures.mkdir(parents=True, exist_ok=True)
    local = Path(os.environ["LOCALAPPDATA"])
    target, data = local / "Programs/InnovativeOfficeAI-Preview", local / "InnovativeOfficeAI-Preview"
    exe = target / "app/InnovativeOfficeAI.exe"
    with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as raw:
        work = Path(raw).resolve()
        edge = Path(os.environ["PROGRAMFILES(X86)"]) / "Microsoft/EdgeWebView/Application"
        cut_off([kit / SETUP, system("WindowsPowerShell/v1.0/powershell.exe"), exe,
                 *edge.glob("*/msedgewebview2.exe")])

        notice = kit / "package/app/NOTICE.md"
        original = notice.read_bytes()
        notice.write_bytes(original + b" ")
        done = install(kit)
        notice.write_bytes(original)
        check("a changed file stops the setup", done.returncode == 1 and not target.exists(), done.stdout)
        planted = kit / "package/app/planted.dll"
        planted.write_bytes(b"MZ")
        done = install(kit)
        planted.unlink()
        check("a planted file stops the setup", done.returncode == 1 and not target.exists(), done.stdout)
        names = kit / "package/SHA256SUMS.txt"
        original = names.read_bytes()
        names.write_bytes(original + b"\n")
        done = install(kit)
        names.write_bytes(original)
        check("a changed list stops the setup", done.returncode == 1 and not target.exists(), done.stdout)

        done = install(kit, "--desktop-shortcut", "--log", str(pictures / "setup.log"))
        if not check("installs without internet, administrator question or developer tools", done.returncode == 0
                     and not changed(kit, target), done.stdout + done.stderr):
            return 1
        places = links()
        check("Start menu and desktop shortcuts point to the program", set(places) == {"Programs", "DesktopDirectory"}
              and all(Path(link[0]) == exe for link in places.values()), places)
        listed, version = entry(), (target / "VERSION.txt").read_text(encoding="ascii").strip()
        check("Windows lists the program with its version", listed.get("DisplayVersion") == version
              and Path(str(listed.get("InstallLocation"))) == target, listed)
        from package_inventory import problems

        lacking = problems(target / "app")
        check("screens, templates, icons, fonts, licences and the list of parts are installed", not lacking, lacking)
        size = sum(item.stat().st_size for item in target.rglob("*") if item.is_file()) // 1024 ** 2
        check(f"the installed program takes {size} MB of the disk, at most 1536", size <= 1536, size)
        started(target, work / "data", "installed")
        # One broken part must not hide the result of repair, upgrade and removal.
        for name, part in (("icon", lambda: icon(exe, work)), ("tools", lambda: tools(target, work)),
                           ("window", lambda: window(places["Programs"], pictures))):
            try:
                part()
            except Exception as error:
                check(f"the check of the installed {name} itself", False, f"{type(error).__name__}: {error}")
        mine = data / "mine.txt"
        mine.parent.mkdir(exist_ok=True)
        mine.write_text("mine", encoding="ascii")
        # Where the window that was opened from the Start menu put its files, and who may open them.
        rights = subprocess.run([str(system("icacls.exe")), str(data / "db")], capture_output=True, text=True,  # noqa: S603
                                check=False).stdout
        check("the program's files are in this person's LocalAppData, closed to others",
              (data / "db/app.sqlite3").is_file() and bool(rights) and not any(
                  name in rights for name in ("Everyone", "BUILTIN\\Users", "Authenticated Users")), rights)
        roaming = [item.name for item in Path(os.environ["APPDATA"]).iterdir() if "innovative" in item.name.lower()]
        check("nothing is in the roaming folder", not roaming, roaming)
        (data / "settings.json").write_text(json.dumps(CHOICES), encoding="utf-8")
        letter = Path.home() / "Documents/ioai-letter.docx"
        letter.parent.mkdir(exist_ok=True)
        letter.write_bytes(b"a document of this person")

        (target / "app/NOTICE.md").unlink()
        (target / "app/_internal/ui/index.html").write_bytes(b"damaged")
        done = install(kit)
        check("repair puts damaged and missing files back", done.returncode == 0 and not changed(kit, target),
              done.stdout + done.stderr)

        next_kit = newer(kit, work)
        done = install(next_kit)
        check("a newer setup upgrades it", done.returncode == 0 and not changed(next_kit, target)
              and entry().get("DisplayVersion") == version + ".1", done.stdout + done.stderr)
        check("the translator's files are not doubled",
              not (target / "app/_internal/translation-models/translation-models").exists())
        started(target, work / "data", "upgraded")
        started(target, data, "upgraded, with this person's files")
        kept = json.loads((data / "settings.json").read_text(encoding="utf-8"))
        check("the person's settings stay after an upgrade", kept | CHOICES == kept, kept)
        check("the person's documents stay after an upgrade", mine.read_text(encoding="ascii") == "mine"
              and letter.read_bytes() == b"a document of this person")
        done = install(kit)
        check("an older setup does not replace it", done.returncode == 1 and not changed(next_kit, target),
              done.stdout)

        command = str(entry().get("UninstallString"))
        done = subprocess.run(command, env=plain_environment(), capture_output=True, text=True,  # noqa: S603
                              timeout=600, check=False)
        check("removal takes the program, its shortcuts and its entry away", done.returncode == 0
              and not target.exists() and not links() and not entry(), done.stdout + done.stderr)
        check("the person's files stay", mine.read_text(encoding="ascii") == "mine" and letter.is_file()
              and (data / "db/app.sqlite3").is_file())
    print("failures:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
