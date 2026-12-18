"""Real LibreOffice. No engine is mocked here. Skips mean NOT RUN, never a pass.

Only synthetic documents created by these tests are ever opened.
"""

import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import docx
import psutil
import pytest

from core.private_dirs import ensure_private_directory
from engine.adapter import (
    ENGINE_MEMORY_LIMIT,
    ENGINE_PROCESS_LIMIT,
    EXTENSIONS,
    check_package,
    create_blank_document,
)
from engine.detect import Engine, detect
from engine.profile import SETTINGS, write_hardened_profile
from jobs.process_runner import clean_environment, run_worker
from jobs.registry import JobFailed, JobStopped

FIXTURE = Path(__file__).with_name("uno_fixture.py")
ENGINE = detect()
pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
HINDI = "नमस्ते दुनिया — सरकारी पत्र २०२६ क्षत्रिय श्रद्धा"
# Allows macros: used only as the control that shows a fixture really is hostile.
PERMISSIVE = (
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "0"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "false"),
)


def engine_processes(marker: Path) -> list[int]:
    needle = marker.as_uri().lower()
    found = []
    for process in psutil.process_iter(["cmdline", "name"]):
        line = " ".join(process.info["cmdline"] or []).lower()
        if needle in line or str(marker).lower() in line:
            found.append(process.pid)
    return found


def new_workdir(tmp_path: Path, name: str = "work") -> Path:
    return ensure_private_directory(tmp_path / name)


def create(document_type: str, workdir: Path, timeout: float = 150, stop: threading.Event | None = None,
           report: Any = lambda _: None) -> tuple[Path, dict[str, Any]]:
    return create_blank_document(
        ENGINE, document_type, workdir, "f" * 32, stop or threading.Event(), time.monotonic() + timeout, report
    )


def fixture(workdir: Path, action: str, settings: tuple[tuple[str, str, str], ...], **params: Any) -> dict[str, Any]:
    profile = write_hardened_profile(workdir / f"profile-{secrets.token_hex(4)}", settings)
    request = {
        "action": action, "soffice": str(ENGINE.soffice), "profile_url": profile.as_uri(),
        "pipe": "ioai-test-" + secrets.token_hex(16), **params,
    }
    return run_worker(
        [str(ENGINE.python), "-s", "-P", "-B", str(FIXTURE)], clean_environment(workdir), workdir,
        {"params": request}, ENGINE_MEMORY_LIMIT, ENGINE_PROCESS_LIMIT, threading.Event(),
        time.monotonic() + 150, lambda _: None,
    )


@pytest.mark.parametrize("document_type", ["writer", "sheets", "slides"])
def test_a_real_blank_document_is_created_and_reopens(tmp_path: Path, document_type: str) -> None:
    """TEST-ENG-01"""
    workdir = new_workdir(tmp_path, "काम का फ़ोल्डर")
    progress: list[int] = []
    output, timings = create(document_type, workdir, report=progress.append)
    assert output.suffix == EXTENSIONS[document_type]
    check_package(output, document_type)
    with zipfile.ZipFile(output) as package:
        content_types = package.read("[Content_Types].xml").decode()
        ET.fromstring(package.read("[Content_Types].xml"))  # noqa: S314 - our own output
    expected = {"writer": "wordprocessingml", "sheets": "spreadsheetml", "slides": "presentationml"}
    assert expected[document_type] in content_types
    if document_type == "writer":
        # An independent library opens it too.
        assert docx.Document(str(output)).paragraphs is not None
    assert progress == [10, 40, 75]
    assert set(timings) == {"engine_start_ms", "create_ms", "reopen_ms"}
    assert engine_processes(workdir) == []
    (tmp_path / f"timing-{document_type}.txt").write_text(str(timings), encoding="utf-8")
    print(document_type, timings)


@pytest.mark.parametrize("how", ["cancel", "timeout"])
def test_stopping_an_engine_leaves_no_process(tmp_path: Path, how: str) -> None:
    """TEST-ENG-04: stopped while soffice is starting or running."""
    workdir = new_workdir(tmp_path)
    stop = threading.Event()
    seen: list[int] = []

    def watch(value: int) -> None:
        if value == 10:
            deadline = time.monotonic() + 30
            # One process: the restricted launcher starts soffice.bin directly.
            while not engine_processes(workdir) and time.monotonic() < deadline:
                time.sleep(0.05)
            seen.extend(engine_processes(workdir))
            if how == "cancel":
                stop.set()
            else:
                time.sleep(6)

    with pytest.raises(JobStopped):
        create("writer", workdir, timeout=5 if how == "timeout" else 100, stop=stop, report=watch)
    assert seen, "the engine never started, so the test proved nothing"
    deadline = time.monotonic() + 10
    while engine_processes(workdir) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert engine_processes(workdir) == []


def test_the_engine_opens_no_network_listener_or_connection(tmp_path: Path) -> None:
    """TEST-SEC-08: sampled sockets only; this is not a network capture (TEST-OFF-01)."""
    workdir = new_workdir(tmp_path)
    samples: list[str] = []
    done = threading.Event()

    def sample() -> None:
        while not done.is_set():
            for pid in engine_processes(workdir):
                try:
                    for item in psutil.Process(pid).net_connections(kind="inet"):
                        samples.append(f"{item.status} {item.laddr} {item.raddr}")
                except psutil.Error:
                    continue
            time.sleep(0.05)

    sampler = threading.Thread(target=sample)
    sampler.start()
    try:
        create("writer", workdir)
    finally:
        done.set()
        sampler.join()
    assert samples == []


@pytest.mark.parametrize("event", ["OnLoad", "OnUnload"])
def test_document_macros_are_blocked_by_the_hardened_profile(tmp_path: Path, event: str) -> None:
    """TEST-SEC-08: T-08, with a control proving the fixture's macro really runs when allowed.

    Documents are loaded visibly: for hidden documents these events did not fire even in the control.
    """
    workdir = new_workdir(tmp_path)
    marker = workdir / "macro-ran.txt"
    hostile = workdir / "hostile.odt"
    fixture(
        workdir, "make_macro_document", PERMISSIVE, path=str(hostile), marker_url=marker.as_uri(), events=[event]
    )
    marker.unlink(missing_ok=True)
    common = {"path": str(hostile), "pdf": str(workdir / "out.pdf"), "settle": 2, "hidden": False}
    fixture(workdir, "open_document", PERMISSIVE, macro_mode=4, **common)
    assert marker.exists(), "control failed: the macro did not run even when allowed"
    marker.unlink()
    # As opened by a user (the profile decides), and even if a caller asks to run macros.
    for mode in (None, 4):
        result = fixture(workdir, "open_document", SETTINGS, macro_mode=mode, **common)
        assert result["opened"] is True
        assert not marker.exists(), f"macro ran with mode {mode}"


def test_the_hardened_settings_are_what_the_running_engine_uses(tmp_path: Path) -> None:
    """TEST-SEC-08: read back through LibreOffice's configuration service.

    This shows the settings are applied, not that every network fetch is prevented: no control in this
    headless setup made LibreOffice fetch a linked image or section, so that behaviour is NOT RUN.
    """
    workdir = new_workdir(tmp_path)
    reply = fixture(workdir, "read_settings", SETTINGS, keys=[[path, name] for path, name, _ in SETTINGS])
    checked = 0
    for (path, name, wanted), effective in zip(SETTINGS, reply["values"], strict=True):
        if "Job['UpdateCheck']" in path and effective.startswith("unreadable"):
            continue  # The updater component is not installed here.
        assert effective == wanted, (path, name)
        checked += 1
    assert checked >= 9


def test_application_engine_code_never_invokes_document_scripts() -> None:
    """TEST-SEC-08: the scripting API bypasses document macro security (observed with the real engine).

    Owner-approved refinement (B22): `executeDispatch` is allowed at exactly one audited call site, the fixed-allowlist
    `Commands.dispatch` of the embedded editor; its positive and negative tests are in test_editor_dispatch_security.py.
    """
    for source in (Path(__file__).resolve().parents[2] / "apps/backend/engine").glob("*.py"):
        text = source.read_text(encoding="utf-8")
        for name in ("getScriptProvider", "getScript(", "XScript", "dispatchURL"):
            assert name not in text, (source.name, name)
        if source.name != "editor_agent.py":
            assert "executeDispatch" not in text, source.name
        else:
            assert text.count("helper.executeDispatch(") == 1


def test_hindi_docx_keeps_its_text_in_the_engine(tmp_path: Path) -> None:
    """TEST-ENG-05: a synthetic DOCX written by python-docx, opened by LibreOffice."""
    workdir = new_workdir(tmp_path, "हिन्दी दस्तावेज़")
    source = workdir / "पत्र.docx"
    document = docx.Document()
    document.add_paragraph(HINDI)
    document.save(str(source))
    result = fixture(workdir, "open_document", SETTINGS, path=str(source), pdf=str(workdir / "पत्र.pdf"), settle=0)
    assert result == {"opened": True, "text": HINDI, "rendered": True}
    assert (workdir / "पत्र.pdf").stat().st_size > 500


def test_an_unsupported_or_absent_engine_fails_without_pretending(tmp_path: Path) -> None:
    """TEST-UI-05"""
    for engine in (Engine("missing"), Engine("unsupported", "7.0.0.0", tmp_path)):
        with pytest.raises(JobFailed, match="engine_unavailable"):
            create_blank_document(
                engine, "writer", tmp_path, "0" * 32, threading.Event(), time.monotonic() + 5, lambda _: None
            )
    assert list(tmp_path.iterdir()) == []


MALFORMED = {
    "empty.docx": b"",
    "noise.docx": bytes(range(256)) * 64,
    "truncated.xlsx": b"PK\x03\x04" + b"\x00" * 40,
    "broken.odt": b'<?xml version="1.0"?><office:document><unclosed>',
}


@pytest.mark.parametrize("name", sorted(MALFORMED))
def test_a_malformed_file_ends_cleanly_in_the_engine(tmp_path: Path, name: str) -> None:
    """TEST-ENG-09: synthetic broken inputs. The engine may refuse them or import them as text; it must end."""
    workdir = new_workdir(tmp_path)
    source = workdir / name
    source.write_bytes(MALFORMED[name])
    started = time.monotonic()
    try:
        result = fixture(workdir, "open_document", SETTINGS, path=str(source), pdf=str(workdir / "o.pdf"), settle=0)
    except (JobFailed, JobStopped) as error:
        result = {"failed": type(error).__name__}
    assert time.monotonic() - started < 120
    assert source.read_bytes() == MALFORMED[name], "the input is never modified"
    assert engine_processes(workdir) == []
    print(name, sorted(result))


@pytest.mark.parametrize("content", [b"", b"not a zip", b"PK\x05\x06" + b"\x00" * 18])
def test_a_broken_output_is_never_accepted(tmp_path: Path, content: bytes) -> None:
    """TEST-ENG-09"""
    path = tmp_path / "out.docx"
    path.write_bytes(content)
    with pytest.raises(JobFailed, match="output_invalid"):
        check_package(path, "writer")
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(JobFailed, match="output_invalid"):
        check_package(path, "writer")
