"""Security of the VISIBLE LibreOffice editor and the engine's pipes, with real LibreOffice.

Synthetic documents in temporary folders only. LibreOffice windows open briefly. Skips are NOT RUN.
"""

import base64
import ctypes
import json
import os
import re
import secrets
import subprocess
import sys
import time
import zipfile
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

import docx
import pytest
from docx.shared import Inches
from editor_probe import Endpoint, processes_under, stop_all, wait_for_window, window_titles
from test_engine_real import PERMISSIVE, fixture

from core import private_dirs
from core.private_dirs import ensure_private_directory
from engine import editor
from engine.detect import detect
from engine.editor import editor_command, editor_environment, launch_editor
from engine.profile import SETTINGS, write_hardened_profile

ENGINE = detect()
pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")

_SCRIPTING = "/org.openoffice.Office.Common/Security/Scripting"
_WRITER_LINKS = "/org.openoffice.Office.Writer/Content/Update"
NO_PROXY = (("/org.openoffice.Inet/Settings", "ooInetProxyType", "0"),)
QUIET = (
    ("/org.openoffice.Office.Common/Misc", "FirstRun", "false"),
    ("/org.openoffice.Office.Common/Misc", "ShowTipOfTheDay", "false"),
)
# CONTROL ONLY: links allowed. Requests happen only if the document's folder is also trusted.
LINKS_ALLOWED = QUIET + NO_PROXY + (
    (_SCRIPTING, "BlockUntrustedRefererLinks", "false"),
    (_WRITER_LINKS, "Link", "2"),
)
# The same, with the single protection restored.
ONLY_WRITER_LINKS_NEVER = QUIET + NO_PROXY + (
    (_SCRIPTING, "BlockUntrustedRefererLinks", "false"),
    (_WRITER_LINKS, "Link", "0"),
)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWMjWwAAAABJRU5ErkJggg=="
)


@pytest.fixture
def endpoint() -> Iterator[Endpoint]:
    server = Endpoint()
    yield server
    server.close()


def linked_document(work: Path, kind: str, url: str) -> Path:
    if kind == "html":
        path = work / "linked.html"
        path.write_text(f'<!DOCTYPE html><html><body><p>x</p><img src="{url}" width="80" height="80"></body></html>')
        return path
    if kind == "odt":
        path = work / "linked.fodt"
        path.write_text(
            '<?xml version="1.0" encoding="UTF-8"?><office:document '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
            'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.3" '
            'office:mimetype="application/vnd.oasis.opendocument.text"><office:body><office:text><text:p>'
            '<draw:frame draw:name="r" text:anchor-type="as-char" svg:width="3cm" svg:height="3cm">'
            f'<draw:image xlink:href="{url}" xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/>'
            "</draw:frame></text:p></office:text></office:body></office:document>",
            encoding="utf-8",
        )
        return path
    image = work / "pixel.png"
    image.write_bytes(PNG)
    document = docx.Document()
    document.add_picture(str(image), width=Inches(1))
    embedded = work / "embedded.docx"
    document.save(str(embedded))
    path = work / "linked.docx"
    with zipfile.ZipFile(embedded) as source, zipfile.ZipFile(path, "w") as target:
        for item in source.infolist():
            if item.filename.startswith("word/media/"):
                continue
            data = source.read(item.filename)
            if item.filename == "word/_rels/document.xml.rels":
                text = data.decode()
                start = text.index('Target="media/')
                end = text.index('"', start + 8)
                data = (text[:start] + f'Target="{url}" TargetMode="External' + text[end:]).encode()
            elif item.filename == "word/document.xml":
                data = data.decode().replace("r:embed=", "r:link=").encode()
            target.writestr(item, data)
    return path


def trust_folder(profile: Path, folder: Path) -> None:
    """Marks a folder as a trusted location in a throwaway test profile."""
    registry = profile / "user" / "registrymodifications.xcu"
    item = (
        f'<item oor:path="{_SCRIPTING}"><prop oor:name="SecureURL" oor:op="fuse">'
        f"<value><it>{folder.as_uri()}</it></value></prop></item>\n"
    )
    registry.write_text(
        registry.read_text(encoding="utf-8").replace("</oor:items>", item + "</oor:items>"), encoding="utf-8"
    )


def open_visibly(work: Path, document: Path, settings: tuple[tuple[str, str, str], ...], trusted: bool) -> Path:
    profile = write_hardened_profile(work / f"profile-{secrets.token_hex(4)}", settings)
    if trusted:
        trust_folder(profile, work)
    subprocess.Popen(  # noqa: S603 - detected program and test-created document
        editor_command(ENGINE, profile, document), env=editor_environment(), cwd=work,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode = 0  # reaped through psutil in stop_all
    return profile


EVIDENCE: list[dict[str, object]] = []


@pytest.fixture(scope="module", autouse=True)
def save_evidence(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    yield
    folder = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path_factory.mktemp("evidence"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "editor-network-evidence.json").write_text(json.dumps(EVIDENCE, indent=1), encoding="utf-8")


@pytest.mark.parametrize("kind", ["docx", "odt", "html"])
def test_linked_images_are_blocked_in_the_visible_editor(tmp_path: Path, endpoint: Endpoint, kind: str) -> None:
    """TEST-SEC-27: a control must show the same document making a request before blocking counts."""
    cases = (
        ("control: links allowed, trusted folder", LINKS_ALLOWED, True),
        ("one protection restored: Writer never updates links", ONLY_WRITER_LINKS_NEVER, True),
        ("shipped profile, folder deliberately trusted, no proxy", SETTINGS + NO_PROXY, True),
        ("shipped profile as shipped", SETTINGS, False),
    )
    for label, settings, trusted in cases:
        work = ensure_private_directory(tmp_path / f"case-{secrets.token_hex(3)}")
        name = f"{kind}-{secrets.token_hex(4)}.png"
        document = linked_document(work, kind, f"{endpoint.url}/{name}")
        before = len(endpoint.requests)
        profile = open_visibly(work, document, settings, trusted)
        try:
            assert wait_for_window(profile, document.name), f"{label}: the document window never appeared"
            deadline = time.monotonic() + 8
            while len(endpoint.requests) == before and time.monotonic() < deadline:
                time.sleep(0.2)
        finally:
            stop_all(profile)
        seen = endpoint.requests[before:]
        EVIDENCE.append({"fixture": kind, "case": label, "requests": seen})
        if label.startswith("control"):
            assert seen and all(item["path"] == f"/{name}" for item in seen), "control failed: nothing was fetched"
            assert "LibreOffice" in seen[0]["agent"]
        else:
            assert seen == [], label


@pytest.mark.parametrize("kind", ["docx", "odt"])
def test_linked_images_are_blocked_in_the_headless_engine(tmp_path: Path, endpoint: Endpoint, kind: str) -> None:
    """TEST-SEC-28: the same control rule for the supervised engine."""
    for label, settings, expected in (("control", LINKS_ALLOWED, True), ("shipped", SETTINGS + NO_PROXY, False)):
        work = ensure_private_directory(tmp_path / label)
        name = f"headless-{kind}-{label}.png"
        document = linked_document(work, kind, f"{endpoint.url}/{name}")
        before = len(endpoint.requests)
        fixture(
            work, "open_document", settings, path=str(document), pdf=str(work / "o.pdf"), settle=5, hidden=False,
            trusted=str(work), macro_mode=4 if expected else 0, update_mode=3 if expected else 0,
        )
        seen = endpoint.requests[before:]
        EVIDENCE.append({"fixture": kind, "case": f"headless {label}", "requests": seen})
        if expected and not seen:
            pytest.skip("NOT RUN: no headless control request was observed, so blocking cannot be shown here")
        assert bool(seen) == expected, label


def test_on_open_macros_are_blocked_in_the_visible_editor(tmp_path: Path) -> None:
    """TEST-SEC-29: the editor the user sees, opened as the product opens it, with a permissive control."""
    work = ensure_private_directory(tmp_path / "macro")
    marker = work / "macro-ran.txt"
    hostile = work / "hostile.odt"
    fixture(work, "make_macro_document", PERMISSIVE, path=str(hostile), marker_url=marker.as_uri(), events=["OnLoad"])
    marker.unlink(missing_ok=True)
    control = open_visibly(work, hostile, QUIET + PERMISSIVE, False)
    try:
        assert wait_for_window(control, "hostile.odt")
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert marker.exists(), "control failed: the macro did not run in the permissive editor"
    finally:
        stop_all(control)
    marker.unlink()
    # A fresh copy: ending the control editor leaves a lock file that would prompt "Document in use".
    second = work / "hostile-in-product.odt"
    second.write_bytes(hostile.read_bytes())
    root = ensure_private_directory(work / "profiles")
    launch_editor(ENGINE, root, second)
    try:
        assert wait_for_window(root, second.name)
        time.sleep(6)
        assert not marker.exists(), "the macro ran in the product's editor"
    finally:
        stop_all(root)
        _reap()


def _reap() -> None:
    for process, _ in editor._editors:
        process.wait(timeout=20)
    editor._editors.clear()


if sys.platform != "win32":
    pytest.skip("NOT RUN: drives real windows of the Windows editor", allow_module_level=True)

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def instance_pipes() -> set[str]:
    return {name for name in os.listdir("\\\\.\\pipe\\") if "SingleOfficeIPC" in name}  # noqa: PTH208


def synthetic_docx(path: Path) -> Path:
    document = docx.Document()
    document.add_paragraph("synthetic")
    document.save(str(path))
    return path


def test_a_stalled_instance_pipe_cannot_block_later_documents(tmp_path: Path) -> None:
    """TEST-SEC-30: review J1 and J2. GENERIC_READ is the access the pipe grants to other accounts.

    Reproduced before the fix: with one shared profile this connection stopped the second window and the
    pipe name was the same at the next launch.
    """
    work = ensure_private_directory(tmp_path / "pipes")
    root = ensure_private_directory(work / "profiles")
    before = instance_pipes()
    handle = None
    try:
        launch_editor(ENGINE, root, synthetic_docx(work / "first.docx"))
        assert wait_for_window(root, "first.docx")
        time.sleep(1)
        first = instance_pipes() - before
        assert len(first) == 1
        handle = kernel32.CreateFileW("\\\\.\\pipe\\" + next(iter(first)), 0x80000000, 0, None, 3, 0, None)
        assert handle not in (None, wintypes.HANDLE(-1).value), "the read-only connection was not accepted"
        launch_editor(ENGINE, root, synthetic_docx(work / "second.docx"))
        assert wait_for_window(root, "second.docx", 40), "a stalled pipe blocked a later document"
        time.sleep(1)
        second = instance_pipes() - before - first
        assert len(second) == 1 and second != first, "each launch has its own unpredictable pipe name"
        profiles = [item for item in root.iterdir() if item.is_dir()]
        assert len(profiles) == 2
    finally:
        if handle:
            kernel32.CloseHandle(handle)
        stop_all(root)
        _reap()
    assert processes_under(root) == []
    # Both editors were killed with a document open. Since AutoRecovery runs (2026-12-07) they have recorded a recovery
    # list, so their profiles are PRESERVED rather than deleted (review L2). Either way none stays in the working root.
    editor.remove_unused_profiles(root)
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("which", ["engine", "editor"])
def test_pipes_give_other_accounts_no_write_access(tmp_path: Path, which: str) -> None:
    """TEST-SEC-24: the access list LibreOffice puts on its pipes. Not a test with a second account."""
    work = ensure_private_directory(tmp_path / which)
    root = ensure_private_directory(work / "profiles")
    before = instance_pipes()
    name = "ioai-acl-" + secrets.token_hex(12)
    process = None
    try:
        if which == "engine":
            profile = write_hardened_profile(root / "headless", SETTINGS)
            process = subprocess.Popen(  # noqa: S603 - detected program
                [str(ENGINE.soffice), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible",
                 "--nologo", "--nodefault", "--norestore", f"--accept=pipe,name={name};urp;"],
                env=editor_environment(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            launch_editor(ENGINE, root, synthetic_docx(work / "acl.docx"))
            assert wait_for_window(root, "acl.docx")
        deadline = time.monotonic() + 60
        found: set[str] = set()
        while time.monotonic() < deadline:
            every = set(os.listdir("\\\\.\\pipe\\"))  # noqa: PTH208
            found = {item for item in every if name in item} if which == "engine" else instance_pipes() - before
            if found:
                break
            time.sleep(0.2)
        assert found
        for pipe in found:
            sddl = pipe_security(pipe)
            user = str(private_dirs._current_user_sid())
            assert sddl.startswith(f"O:{user}D:"), sddl
            others = [
                entry.split(";") for entry in re.findall(r"\(([^()]*)\)", sddl)
                if entry.rsplit(";", 1)[-1] not in {user, "SY", "BA"}
            ]
            assert others, "expected the measured read-only entries"
            for entry in others:
                # FR is file read: no write data, no extra instance, no permission or owner change.
                assert (entry[0], entry[2]) == ("A", "FR"), sddl
    finally:
        stop_all(root)
        if process is not None:
            process.wait(timeout=20)
        _reap()


advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
advapi32.GetSecurityInfo.argtypes = [
    wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
]
advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
]
kernel32.LocalFree.argtypes = [ctypes.c_void_p]


def pipe_security(pipe: str) -> str:
    """Owner and access list of a pipe, read through a READ_CONTROL handle."""
    handle = kernel32.CreateFileW("\\\\.\\pipe\\" + pipe, 0x00020000, 0, None, 3, 0, None)
    assert handle not in (None, wintypes.HANDLE(-1).value)
    try:
        descriptor, text = ctypes.c_void_p(), ctypes.c_void_p()
        assert advapi32.GetSecurityInfo(handle, 6, 0x5, None, None, None, None, ctypes.byref(descriptor)) == 0
        assert advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, 1, 0x5, ctypes.byref(text), None
        )
        try:
            return ctypes.wstring_at(text)
        finally:
            kernel32.LocalFree(text)
            kernel32.LocalFree(descriptor)
    finally:
        kernel32.CloseHandle(handle)

def test_no_editor_is_left_by_the_headless_engine_and_titles_are_visible_only_while_running(tmp_path: Path) -> None:
    """TEST-ENG-04: helper sanity; a stopped editor leaves no window."""
    root = ensure_private_directory(tmp_path / "profiles")
    try:
        launch_editor(ENGINE, root, synthetic_docx(tmp_path / "gone.docx"))
        assert wait_for_window(root, "gone.docx")
    finally:
        stop_all(root)
        _reap()
    assert window_titles(root) == [] and processes_under(root) == []
