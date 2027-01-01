"""Installs the built alpha into a temporary folder, exercises it and uninstalls it. No window is opened.

    .venv\\Scripts\\python.exe scripts\\packaging\\verify_alpha.py build\\alpha\\<name>.zip

Exit 0 only if every check passes. The programs run with a PATH of Windows folders only. This is NOT a clean-machine
test: the build host's runtimes can hide a missing prerequisite.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

failures = 0


def check(name: str, passed: bool, detail: str = "") -> None:
    global failures
    failures += not passed
    print(f"{'PASS' if passed else 'FAIL'} {name}" + ("" if passed else f": {detail[-600:]}"))


def native_requests(job: Path, internal: Path) -> list[tuple[str, dict[str, object], str]]:
    import pypdf
    from PIL import Image, ImageDraw, ImageFont

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    pdf = job / "in.pdf"
    with pdf.open("wb") as handle:
        writer.write(handle)
    picture = job / "in.png"
    image = Image.new("L", (900, 200), 255)
    ImageDraw.Draw(image).text((40, 60), "Packaged check 4821", font=ImageFont.truetype("arial.ttf", 48), fill=0)
    image.save(picture)

    def request(target: str, params: dict[str, object]) -> dict[str, object]:
        return {"target": target, "params": params, "workdir": str(job)}

    preview = {"operation": "preview", "inputs": [str(pdf)], "staging": str(job), "options": {"page": 1}}
    return [
        ("packaged worker renders a PDF page with PDFium", request("engine.pdf:run", preview), '"page": 1'),
        ("packaged recognition reads English with Hindi data loaded", request(
            "engine.ocr:recognize",
            {"image": str(picture), "language": "hin+eng", "language_dir": str(internal / "language-data")},
        ), "Packaged check"),
    ]


def contained_requests(exe: str, job: Path, internal: Path, temp: Path) -> None:
    """The installed program as the worker INSIDE the container, doing real work on files made here."""
    import threading
    import time
    import uuid

    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "apps" / "backend"), str(root / "apps" / "desktop")]
    from core.private_dirs import ensure_private_directory
    from jobs import parser_boundary
    from jobs.registry import JobKind

    (job / "note.txt").write_text("Packaged check of a document", encoding="utf-8")
    parser_boundary.worker_command = lambda module="jobs.worker_main": [exe, "--worker", module]
    boundary = parser_boundary.ParserBoundary(ensure_private_directory(temp))
    cases = (
        ("contained packaged PDF preview", "engine.pdf:run", True,
         {"operation": "preview", "inputs": [str(job / "in.pdf")], "options": {"page": 1}}, "inputs"),
        ("contained packaged document text reading", "engine.extract:run", True,
         {"inputs": [str(job / "note.txt")]}, "inputs"),
        ("contained packaged recognition", "engine.ocr:recognize", False,
         {"image": str(job / "in.png"), "language": "hin+eng", "program": str(internal / "tesseract")}, "image"),
    )
    for name, target, no_children, params, key in cases:
        staging = ensure_private_directory(temp / uuid.uuid4().hex)
        folders = None
        if not no_children:
            folders = {"language_dir": (list((internal / "language-data").glob("*.traineddata")), 64 * 1024 * 1024)}
        kind = JobKind(name="verify", timeout_seconds=120, target=target, process_limit=4)
        try:
            boundary.run(
                kind, uuid.uuid4().hex, {**params, "staging": str(staging)}, threading.Event(),
                time.monotonic() + 120, lambda _: None, inputs={key: 32 * 1024 * 1024},
                outputs=("page.png", "result.json"), no_children=no_children, folders=folders,
            )
            if target == "engine.pdf:run":
                check(name, (staging / "page.png").read_bytes().startswith(bytes([0x89]) + b"PNG"), "no picture")
            else:
                text = json.loads((staging / "result.json").read_bytes())["text"]
                check(name, "Packaged check" in text, text)
        except Exception as error:
            check(name, False, f"{type(error).__name__} {getattr(error, 'code', error)}")


def assistant_checks(
    pack: Path, work: Path, target: Path, script: Callable[..., subprocess.CompletedProcess[bytes]]
) -> None:
    """Installs the AI add-on, then one real answer and one real document read using the installed files."""
    import threading
    import time

    import django

    # The service's job model needs Django configured; the schema settings use no database file.
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.schema")
    django.setup()
    from engine import assistant, assistant_models
    from engine.assistant_history import History
    from engine.assistant_service import AssistantService

    folder = target / "app" / "_internal" / "assistant-models"
    with zipfile.ZipFile(pack) as pack_zip:
        pack_zip.extractall(work / "ai")  # noqa: S202 - our own build output
    installer = work / "ai" / "Install-Assistant.ps1"
    done = script(installer, "-Target", str(target))
    check("assistant add-on installs", done.returncode == 0 and assistant.installed(folder) == "ready",
          done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace"))
    planted = work / "ai" / "assistant-models" / "runtime" / "version.dll"
    planted.write_bytes(b"not listed")
    done = script(installer, "-Target", str(target))
    check("add-on with an unlisted library is refused",
          done.returncode != 0 and not (folder / "runtime" / "version.dll").exists()
          and not Path(f"{folder}.new").exists(), str(done.returncode))
    planted.unlink()
    (work / "ai" / "assistant-models" / "LICENSE-llama.cpp.txt").write_text("damaged", encoding="utf-8")
    done = script(installer, "-Target", str(target))
    check("damaged add-on is refused and changes nothing",
          done.returncode != 0 and assistant.installed(folder) == "ready"
          and (folder / "LICENSE-llama.cpp.txt").read_text(encoding="utf-8") != "damaged", str(done.returncode))
    # The extracted copy is 1.3 GB and no longer needed.
    shutil.rmtree(work / "ai", ignore_errors=True)

    temp = work / "ai-temp"
    service = AssistantService(temp, folder, History(work / "ai-history"))
    pieces: list[str] = []
    from core import memory_budget

    now = memory_budget.snapshot()
    if not memory_budget.fits(assistant_models.STANDARD.need_bytes, now):
        print(f"NOT RUN installed Standard answer: {now.available >> 20} MB available is below its admission budget")
        return
    try:
        if service.problem() is not None:
            raise RuntimeError(service.problem())
        prompt, _ = assistant.build_prompt("chat", "en", "What is the capital of India? Answer in one sentence.")
        service._contained(folder, prompt, ["--ctx-size", "2048", "--predict", "40", "--temp", "0.1"],
                           threading.Event(), time.monotonic() + 300, pieces.append)
        check("installed assistant files answer inside the container", "Delhi" in "".join(pieces), "".join(pieces))
    except Exception as error:
        check("installed assistant files answer inside the container", False,
              f"{type(error).__name__} {getattr(error, 'code', error)}")


def lite_checks(
    pack: Path, work: Path, target: Path, script: Callable[..., subprocess.CompletedProcess[bytes]]
) -> None:
    """Installs the Lite add-on beside whatever is there; integrity, refusals, manifest status, one real answer."""
    import threading
    import time

    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.schema")
    django.setup()
    from core import memory_budget
    from engine import assistant, assistant_models, model_manifest
    from engine.assistant_history import History
    from engine.assistant_service import AssistantService

    spec = assistant_models.LITE
    folder = target / "app" / "_internal" / "assistant-models-lite"
    with zipfile.ZipFile(pack) as pack_zip:
        pack_zip.extractall(work / "lite")  # noqa: S202 - our own build output
    installer = work / "lite" / "Install-Assistant.ps1"
    done = script(installer, "-Target", str(target))
    check("lite add-on installs", done.returncode == 0 and assistant.installed(folder, spec.files) == "ready",
          done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace"))
    # No production key is trusted yet, so the throwaway-signed manifest must NOT be reported as verified.
    check("lite manifest is present and reported untrusted, not verified",
          model_manifest.status(folder, spec) == "untrusted", model_manifest.status(folder, spec))
    planted = work / "lite" / "assistant-models-lite" / "runtime" / "version.dll"
    planted.write_bytes(b"not listed")
    done = script(installer, "-Target", str(target))
    check("lite add-on with an unlisted library is refused",
          done.returncode != 0 and not (folder / "runtime" / "version.dll").exists(), str(done.returncode))
    planted.unlink()
    (work / "lite" / "assistant-models-lite" / "LICENSE-llama.cpp.txt").write_text("damaged", encoding="utf-8")
    done = script(installer, "-Target", str(target))
    check("damaged lite add-on is refused and changes nothing",
          done.returncode != 0 and assistant.installed(folder, spec.files) == "ready", str(done.returncode))
    shutil.rmtree(work / "lite", ignore_errors=True)

    service = AssistantService(work / "lite-temp", target / "app" / "_internal" / "assistant-models",
                               History(work / "lite-history"))
    check("lite alone is a usable install", service.statuses()["lite"] == "ready" and service.problem() is None,
          str(service.statuses()))
    now = memory_budget.snapshot()
    if not memory_budget.fits(spec.need_bytes, now):
        print(f"NOT RUN installed Lite answer: {now.available >> 20} MB available is below its admission budget")
        return
    pieces: list[str] = []
    try:
        service._spec = spec
        prompt, _ = assistant.build_prompt("chat", "en", "What is the capital of India? Answer in one sentence.")
        service._contained(folder, prompt, ["--ctx-size", "2048", "--predict", "40", "--temp", "0.1", "--threads", "2"],
                           threading.Event(), time.monotonic() + 300, pieces.append)
        check("installed lite files answer inside the container", "Delhi" in "".join(pieces), "".join(pieces))
    except Exception as error:
        check("installed lite files answer inside the container", False,
              f"{type(error).__name__} {getattr(error, 'code', error)}")


def main(archive: str) -> int:
    system = Path(os.environ["SYSTEMROOT"])
    powershell = str(system / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    work = Path(tempfile.mkdtemp(prefix="ioai-alphatest-"))
    environment = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "IOAI_", "PSMODULE"))}
    environment |= {"PATH": f"{system / 'System32'};{system}", "IOAI_DATA_DIR": str(work / "data")}

    def run(command: list[str], stdin: bytes = b"", **overrides: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(  # noqa: S603 - the package under test, built locally
            command, input=stdin, capture_output=True, timeout=600, cwd=work, env=environment | overrides, check=False
        )

    def script(path: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
        return run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(path),
                    *arguments])

    with zipfile.ZipFile(archive) as package_zip:
        package_zip.extractall(work)  # noqa: S202 - our own build output
    package = next(p for p in work.iterdir() if p.is_dir())
    target = work / "installed copy"
    done = script(package / "Install.ps1", "-Target", str(target), "-NoShortcut")
    check("install", done.returncode == 0 and target.is_dir(), done.stderr.decode(errors="replace"))
    exe = str(target / "app" / "InnovativeOfficeAI.exe")
    check("LibreOffice worker script shipped", (target / "app/_internal/engine/uno_worker.py").is_file())
    check("Embedded editor agent shipped", (target / "app/_internal/engine/editor_agent.py").is_file())
    unwanted = [p.name for p in (target / "app/_internal").iterdir()
                if p.name.split("-")[0] in ("drf_spectacular", "pytest", "mypy", "ruff")]
    check("no development packages", not unwanted, str(unwanted))

    done = run([exe, "--check"])
    output = done.stdout.decode(errors="replace").strip()
    report = json.loads(output) if output.startswith("{") else {}
    check("self-check starts, serves the UI and stops",
          done.returncode == 0 and report.get("ready") is True and report.get("debug") is False
          and report.get("ui_files", 0) > 0 and report.get("clean_shutdown") is True,
          output + done.stderr.decode(errors="replace"))
    done = run([exe, "--check", "--isolation"])
    output = done.stdout.decode(errors="replace").strip()
    report = json.loads(output) if output.startswith("{") else {}
    check("installed program passes its own protected-area check",
          report.get("parser_isolation") == {"pdf": True, "ocr": True},
          output + done.stderr.decode(errors="replace"))
    done = run([exe, "--check"], IOAI_DATA_DIR="relative")
    check("unsafe data folder refused", done.returncode == 3 and b"data_directory_unavailable" in done.stdout,
          done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace"))

    document = work / "bad.docx"
    document.write_bytes(b"not a package")
    done = run([exe, "--worker", "engine.validator_worker"], json.dumps({"path": str(document)}).encode() + b"\n")
    check("validator worker mode refuses a bad file", done.returncode == 0 and b'"result"' in done.stdout,
          done.stderr.decode(errors="replace"))
    job = work / "job"
    job.mkdir()
    # No shipped job uses this worker yet, so a missing target shows only that the mode starts and answers.
    request = {"target": "jobs.absent:run", "params": {}, "workdir": str(job)}
    done = run([exe, "--worker", "jobs.worker_main"], json.dumps(request).encode() + b"\n")
    check("job worker mode answers", b'{"error": "job_error"}' in done.stdout, done.stderr.decode(errors="replace"))
    done = run([exe, "--worker", "os"])
    check("any other worker name refused", done.returncode == 2, str(done.returncode))

    internal = target / "app" / "_internal"
    developer = [p.name for p in internal.rglob("*") if "dev_mode" in p.name or "fixtures" in p.name]
    check("developer test mode absent", not developer, str(developer))
    check("recognition files shipped", (internal / "tesseract" / "tesseract.exe").is_file()
          and (internal / "tesseract" / "tessdata" / "eng.traineddata").is_file()
          and (internal / "language-data" / "hin.traineddata").is_file())
    # Synthetic inputs made here, run through the PACKAGED worker: shows the shipped native libraries load and work.
    # These run outside the container; the protected-area check above covers the container.
    for name, request, expected in native_requests(job, internal):
        done = run([exe, "--worker", "jobs.worker_main"], json.dumps(request).encode() + b"\n")
        text = done.stdout.decode(errors="replace")
        check(name, expected in text, text[-400:] + done.stderr.decode(errors="replace"))
    contained_requests(exe, job, internal, work / "contained")
    # Read-only: the packaged protection script runs and reports. Nothing here installs a rule.
    done = script(target / "Set-EditorProtection.ps1", "-Action", "Status")
    report = done.stdout.decode(errors="replace")
    reported = done.returncode in (0, 12) and "STATE:" in report
    # Without the engine package on this computer the script must say so and stop.
    absent = done.returncode == 11 and "not installed" in report
    check("packaged protection script reports the state", reported or absent,
          report + done.stderr.decode(errors="replace"))
    pack = Path(archive).resolve().parent / "InnovativeOfficeAI-translation-en-hi.zip"
    if pack.is_file():
        with zipfile.ZipFile(pack) as pack_zip:
            pack_zip.extractall(work / "pack")  # noqa: S202 - our own build output
        done = script(work / "pack" / "Install-Translation.ps1", "-Target", str(target))
        check("translation pack installs", done.returncode == 0, done.stderr.decode(errors="replace"))
        (work / "pack" / "translation-models" / "en-hi" / "config.json").write_text("damaged", encoding="utf-8")
        done = script(work / "pack" / "Install-Translation.ps1", "-Target", str(target))
        kept_files = (internal / "translation-models" / "en-hi" / "config.json").read_bytes() != b"damaged"
        check("damaged pack is refused and changes nothing", done.returncode != 0 and kept_files)
        for direction, text in (("en-hi", "The office is closed."), ("hi-en", "कार्यालय बंद है।")):
            request = {"target": "engine.translate:translate", "workdir": str(job), "params": {
                "models": str(internal / "translation-models"), "direction": direction, "text": text,
                "staging": str(job)}}
            done = run([exe, "--worker", "jobs.worker_main"], json.dumps(request).encode() + b"\n")
            check(f"packaged worker translates {direction}", b'"sentences": 1' in done.stdout,
                  done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace"))
    else:
        print("NOT RUN translation pack checks: no pack beside the package")

    ai = Path(archive).resolve().parent / "InnovativeOfficeAI-assistant-qwen3.5-2b.zip"
    if ai.is_file():
        assistant_checks(ai, work, target, script)
    else:
        print("NOT RUN assistant add-on checks: no add-on beside the package")
    lite = Path(archive).resolve().parent / "InnovativeOfficeAI-assistant-lite-qwen3.5-0.8b.zip"
    if lite.is_file():
        lite_checks(lite, work, target, script)
    else:
        print("NOT RUN lite add-on checks: no Lite add-on beside the package")

    (package / "VERSION.txt").write_text("changed", encoding="utf-8")
    second = work / "second"
    done = script(package / "Install.ps1", "-Target", str(second), "-NoShortcut")
    check("changed file stops the install", done.returncode != 0 and not second.exists(), str(done.returncode))
    (package / "VERSION.txt").write_bytes((target / "VERSION.txt").read_bytes())
    (package / "app" / "planted.dll").write_bytes(b"not listed")
    third = work / "third"
    done = script(package / "Install.ps1", "-Target", str(third), "-NoShortcut")
    check("unlisted file stops the install",
          done.returncode != 0 and not third.exists() and b"Unlisted file" in done.stderr,
          done.stderr.decode(errors="replace"))
    # Upgrade the installed copy with provisioned defaults, using a package restored to its listed state.
    (package / "app" / "planted.dll").unlink()
    defaults, log = work / "defaults.json", work / "install.log"
    defaults.write_text('{"theme":"light"}', encoding="utf-8")
    (target / "user-note.txt").write_text("mine", encoding="utf-8")
    done = script(package / "Install.ps1", "-Target", str(target), "-NoShortcut", "-LogFile", str(log))
    check("existing target refused without -Upgrade", done.returncode != 0 and (target / "user-note.txt").is_file())
    done = script(package / "Install.ps1", "-Target", str(target), "-NoShortcut", "-Upgrade", "-Provision",
                  str(defaults), "-LogFile", str(log))
    check("silent upgrade with provisioning", done.returncode == 0 and Path(exe).is_file()
          and (target / "app/_internal/provisioning.json").is_file(), done.stderr.decode(errors="replace"))
    if pack.is_file():
        kept = internal / "translation-models" / "en-hi" / "model.bin"
        check("upgrade keeps the translation files", kept.is_file())
    if ai.is_file():
        check("upgrade keeps the writing assistant", (internal / "assistant-models" / "runtime").is_dir()
              and (internal / "assistant-models" / "qwen3.5-2b-q4_k_m.gguf").is_file())
    if lite.is_file():
        check("upgrade keeps the Lite add-on", (internal / "assistant-models-lite" / "runtime").is_dir()
              and (internal / "assistant-models-lite" / "qwen3.5-0.8b-q4_k_m.gguf").is_file())
    check("upgrade keeps unknown files and application data",
          (Path(f"{target}.previous") / "user-note.txt").is_file() and (work / "data" / "db").is_dir())
    check("install log written", log.is_file() and "FAILED" in log.read_text("utf-8-sig")
          and "Installed to" in log.read_text("utf-8-sig"))
    defaults.write_text('{"proxy":"x"}', encoding="utf-8")
    done = script(package / "Install.ps1", "-Target", str(work / "fourth"), "-NoShortcut", "-Provision", str(defaults))
    check("unknown provisioning setting refused", done.returncode != 0 and not (work / "fourth").exists())
    done = script(target / "Uninstall.ps1")
    check("uninstall removes the program", done.returncode == 0 and not target.exists(),
          done.stderr.decode(errors="replace"))
    check("uninstall keeps application data", (work / "data" / "db").is_dir())
    if failures:
        print(f"work folder (left for inspection): {work}")
    else:
        # Only the folder this run created. A file still held by a program is left rather than forced.
        shutil.rmtree(work, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(str(Path(sys.argv[1]).resolve())))
