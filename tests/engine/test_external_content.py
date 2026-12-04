"""External content in spreadsheets and presentations, with real LibreOffice and a loopback endpoint.

Rule: blocking counts only when the SAME fixture made a request in a permissive control. Requests observed
at one loopback HTTP server are the network evidence. This is not a packet capture: it cannot see DNS, UDP,
other addresses or UNC paths (TEST-OFF-01).
"""

import json
import os
import secrets
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from editor_probe import Endpoint, stop_all, wait_for_window
from link_fixtures import FIXTURES
from test_editor_security import _SCRIPTING, NO_PROXY, QUIET, open_visibly
from test_engine_real import fixture

from core.private_dirs import ensure_private_directory
from engine.detect import detect
from engine.profile import SETTINGS
from jobs.registry import JobFailed

ENGINE = detect()
pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")

# CONTROL ONLY. The document's folder is also marked trusted.
CONTROL = QUIET + NO_PROXY + (
    (_SCRIPTING, "BlockUntrustedRefererLinks", "false"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "0"),
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "2"),
)
PDF_FILTER = {"writer": "writer_pdf_Export", "sheets": "calc_pdf_Export", "slides": "impress_pdf_Export"}
# Linked video is fetched by Windows Media Foundation inside soffice.bin, outside LibreOffice's settings.
UNBLOCKED = {"pptx-media", "odp-media"}
# Writer constructs that LibreOffice 26.8.3 does NOT act on even with every protection switched off (measured:
# no request in the visible editor, in the headless engine, or with an explicit link update). No positive control can
# be built, so "no request" would prove nothing about the profile. They stay as strict expected failures (control) and
# skips (protection): NOT VERIFIED, never PASS. The validator and the network control are the protections.
_INERT = {"visible", "headless"}
NO_CONTROL = {
    name: set(_INERT) for name in (
        "docx-includepicture-field", "docx-includetext-field", "docx-vml-image-link", "docx-altchunk", "docx-frame",
        "docx-attached-template",
    )
}
# The engine does not refresh these on load; the control and the protected run both ask explicitly.
EXPLICIT_UPDATE = {"odt-section-source"}
HEADLESS_ATTEMPTS = 4
WATCH_SECONDS = 10
EVIDENCE: list[dict[str, Any]] = []


@pytest.fixture(scope="module", autouse=True)
def save_evidence(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    yield
    folder = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path_factory.mktemp("evidence"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "external-content-evidence.json").write_text(json.dumps(EVIDENCE, indent=1), encoding="utf-8")


def system_proxy() -> dict[str, Any]:
    """Read-only. A proxy that does not bypass 127.0.0.1 would make 'no request seen' meaningless (review L4)."""
    import winreg

    state: dict[str, Any] = {}
    settings = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, settings) as key:
        for name in ("ProxyEnable", "ProxyServer", "AutoConfigURL", "AutoDetect"):
            try:
                state[name] = winreg.QueryValueEx(key, name)[0]
            except OSError:
                state[name] = None
    return state


@pytest.fixture(scope="module", autouse=True)
def proxy_state() -> dict[str, Any]:
    state = system_proxy()
    EVIDENCE.append({"system_proxy_settings": state})
    return state


@pytest.fixture
def endpoint(proxy_state: dict[str, Any]) -> Iterator[Endpoint]:
    if proxy_state.get("ProxyEnable") or proxy_state.get("AutoConfigURL"):
        pytest.fail(f"NOT VERIFIED: a system proxy is configured, so loopback silence proves nothing: {proxy_state}")
    server = Endpoint()
    yield server
    server.close()


def build(tmp_path: Path, name: str, endpoint: Endpoint) -> tuple[Path, Path]:
    work = ensure_private_directory(tmp_path / f"case-{secrets.token_hex(3)}")
    document = FIXTURES[name][1](work, f"{endpoint.url}/{secrets.token_hex(6)}")
    return work, document


def observe_visible(
    tmp_path: Path, name: str, endpoint: Endpoint, settings: tuple[tuple[str, str, str], ...], trusted: bool,
    wait_for_request: bool,
) -> list[dict[str, Any]]:
    work, document = build(tmp_path, name, endpoint)
    before = len(endpoint.requests)
    profile = open_visibly(work, document, settings, trusted)
    try:
        assert wait_for_window(profile, document.stem), "the document window never appeared"
        deadline = time.monotonic() + WATCH_SECONDS
        while time.monotonic() < deadline and not (wait_for_request and len(endpoint.requests) > before):
            time.sleep(0.2)
    finally:
        stop_all(profile)
    return endpoint.requests[before:]


def load_headless(
    work: Path, name: str, document: Path, settings: tuple[tuple[str, str, str], ...], trusted: bool,
    update_mode: int,
) -> dict[str, Any]:
    # Hidden, because a headless engine that builds a window often crashes. Except for linked media: loaded hidden,
    # nothing is fetched, which would make a request the product has NOT blocked look blocked (R-078).
    return fixture(
        work, "open_document", settings, path=str(document), pdf=str(work / "o.pdf"), settle=5,
        hidden=name not in UNBLOCKED,
        trusted=str(work) if trusted else None, macro_mode=0, update_mode=update_mode,
        pdf_filter=PDF_FILTER[FIXTURES[name][0]], update_links=name in EXPLICIT_UPDATE,
    )


def observe_headless(
    tmp_path: Path, name: str, endpoint: Endpoint, settings: tuple[tuple[str, str, str], ...], trusted: bool,
    update_mode: int,
) -> tuple[list[dict[str, Any]], int]:
    """Returns requests from every attempt and the number of attempts that did not complete.

    A run that crashed shows nothing about blocking, so a completed, rendered run is required.
    """
    before = len(endpoint.requests)
    for crashes in range(HEADLESS_ATTEMPTS):
        work, document = build(tmp_path, name, endpoint)
        try:
            outcome = load_headless(work, name, document, settings, trusted, update_mode)
        except JobFailed as failure:
            print(f"{name}: headless attempt did not complete: {failure}")
            continue
        assert outcome["opened"] and outcome["rendered"], outcome
        return endpoint.requests[before:], crashes
    pytest.fail(f"NOT VERIFIED: {name} never completed in {HEADLESS_ATTEMPTS} headless attempts")


def observe_unblocked_headless(
    tmp_path: Path, name: str, endpoint: Endpoint, settings: tuple[tuple[str, str, str], ...], trusted: bool,
    update_mode: int,
) -> tuple[list[dict[str, Any]], int]:
    """A request is evidence even if the engine then crashes. Silence counts only from a run that completed.

    A run stopped at its deadline before any request was once counted as "nothing fetched".
    """
    before = len(endpoint.requests)
    for crashes in range(HEADLESS_ATTEMPTS):
        work, document = build(tmp_path, name, endpoint)
        try:
            load_headless(work, name, document, settings, trusted, update_mode)
        except JobFailed as failure:
            print(f"{name}: headless engine did not complete: {failure}")
            if len(endpoint.requests) == before:
                continue
        return endpoint.requests[before:], crashes
    pytest.fail(f"NOT VERIFIED: {name} never completed or made a request in {HEADLESS_ATTEMPTS} headless attempts")


def record(name: str, case: str, seen: list[dict[str, Any]], crashes: int = 0) -> None:
    EVIDENCE.append({
        "fixture": name, "case": case, "request_count": len(seen), "incomplete_attempts": crashes,
        "requests": [{"method": item["method"], "agent": item["agent"]} for item in seen],
    })


def params(path: str) -> list[Any]:
    known = pytest.mark.xfail(strict=True, raises=AssertionError, reason="KNOWN UNBLOCKED: linked video is fetched")
    unproven = pytest.mark.skip(reason="NOT VERIFIED: no permissive control fetched this fixture in this path")
    return [
        pytest.param(name, marks=known if name in UNBLOCKED else unproven if path in NO_CONTROL.get(name, ()) else ())
        for name in FIXTURES
    ]


def control_params() -> list[Any]:
    no_control = pytest.mark.xfail(strict=True, raises=AssertionError, reason="NO WORKING CONTROL for this fixture")
    return [
        pytest.param(name, path, marks=no_control if path in NO_CONTROL.get(name, ()) else ())
        for name in FIXTURES
        for path in ("visible", "headless")
    ]


@pytest.mark.parametrize(("name", "path"), control_params())
def test_the_permissive_control_makes_a_request(tmp_path: Path, endpoint: Endpoint, name: str, path: str) -> None:
    """TEST-SEC-33: without this, the blocking result below means nothing."""
    crashes = 0
    if path == "visible":
        seen = observe_visible(tmp_path, name, endpoint, CONTROL, True, wait_for_request=True)
    else:
        work, document = build(tmp_path, name, endpoint)
        before = len(endpoint.requests)
        try:
            load_headless(work, name, document, CONTROL, True, 3)
        except JobFailed as failure:
            # A request seen before a crash is still a request.
            print(f"{name}: control engine did not complete: {failure}")
            crashes = 1
        seen = endpoint.requests[before:]
    record(name, f"{path} control", seen, crashes)
    assert seen, "control failed: nothing was requested"


@pytest.mark.parametrize("name", params("visible"))
def test_external_content_is_not_fetched_by_the_visible_editor(
    tmp_path: Path, endpoint: Endpoint, name: str
) -> None:
    """TEST-SEC-34: the shipped profile, as shipped and with the folder deliberately trusted."""
    results = []
    for case, settings, trusted in (
        ("visible shipped", SETTINGS, False), ("visible shipped, trusted folder", SETTINGS + NO_PROXY, True),
    ):
        seen = observe_visible(tmp_path, name, endpoint, settings, trusted, wait_for_request=False)
        record(name, case, seen)
        results.append((case, len(seen)))
    assert all(count == 0 for _, count in results), results


@pytest.mark.parametrize("name", params("headless"))
def test_external_content_is_not_fetched_by_the_headless_engine(
    tmp_path: Path, endpoint: Endpoint, name: str
) -> None:
    """TEST-SEC-35: as the product loads a file, and with updates forced on in a trusted folder."""
    results = []
    for case, settings, trusted, update_mode in (
        ("headless as the product loads", SETTINGS, False, 0),
        ("headless shipped, trusted folder, updates forced", SETTINGS + NO_PROXY, True, 3),
    ):
        # For known-unblocked content a crash after the request is still evidence of the request.
        if name in UNBLOCKED:
            seen, crashes = observe_unblocked_headless(tmp_path, name, endpoint, settings, trusted, update_mode)
        else:
            seen, crashes = observe_headless(tmp_path, name, endpoint, settings, trusted, update_mode)
        record(name, case, seen, crashes)
        results.append((case, len(seen)))
    assert all(count == 0 for _, count in results), results
