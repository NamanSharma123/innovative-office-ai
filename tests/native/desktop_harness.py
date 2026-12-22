"""Runs the REAL desktop window and inspects it from inside the process. Developer tool; never packaged.

Usage: python desktop_harness.py <data-dir> <ui-dir> <output-dir> <report.json>
It passes an inspector to run_desktop, which only in-process Python code can do. Scripts it runs use
ExecuteScriptAsync, which acts as the page would. The window opens briefly and closes itself.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import django
import psutil

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
STARTED = time.perf_counter()


# The only place the harness may type into a file dialog: the run's own temporary folder. Set by main().
SANDBOX_ROOT: Path | None = None


def require_sandboxed(path: str) -> None:
    """Refuses any path outside the temporary folder of this run."""
    candidate = Path(os.path.normpath(path))
    if SANDBOX_ROOT is None or not candidate.is_absolute() or SANDBOX_ROOT not in candidate.parents:
        raise RuntimeError("refusing a dialog path outside the test sandbox")


def main() -> int:
    data, ui, out, report_path = (Path(value) for value in sys.argv[1:5])
    quick = os.environ.get("IOAI_HARNESS_QUICK") == "1"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import personal_guard

    personal_guard.install()
    global SANDBOX_ROOT
    temporary = Path(tempfile.gettempdir()).resolve()
    if temporary not in data.parent.resolve().parents or personal_guard.is_personal(str(data.parent.resolve())):
        raise SystemExit("the harness only runs below the system temporary folder")
    SANDBOX_ROOT = data.parent
    out.mkdir(parents=True, exist_ok=True)
    django.setup()
    from ioai_launcher import shell
    from ioai_launcher.shell import run_desktop

    if os.environ.get("IOAI_HARNESS_BREAK_GUARDS") == "1":
        def broken(*_: Any) -> None:
            raise RuntimeError("simulated guard failure")

        shell._install_guards = broken
    sandbox = data.parent / "dialog-sandbox"
    sandbox.mkdir(parents=True, exist_ok=True)
    shell.dialog_folder = lambda: str(sandbox)

    report: dict[str, Any] = {}

    def inspect(state: Any, session: Any) -> None:
        # The real firewall of the development machine is deliberately untouched, so protection is declared here for
        # the test only. The gate itself is tested in tests/engine/test_netguard.py.
        from engine import views as engine_views
        from engine.netguard import NetworkProtection

        if engine_views._service is not None:
            engine_views._service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
        try:
            _inspect(state, session, report, data, out, quick)
        except Exception as error:  # reported to the test, which fails on it
            report["error"] = f"{type(error).__name__}: {error}".replace(session.token, "[token]")
        finally:
            report["token_for_leak_check"] = session.token
            report["port"] = session.port
            report["blocked"] = dict(state.blocked)
            state.window.destroy()

    code, failure = run_desktop(data, ui, inspector=inspect)
    report.update(exit_code=code, failure=failure, total_seconds=round(time.perf_counter() - STARTED, 3))
    # The parent test reads this file, checks that the token is nowhere else, then deletes it.
    report_path.write_text(json.dumps(report), encoding="utf-8")
    return code


def _inspect(state: Any, session: Any, report: dict[str, Any], data: Path, out: Path, quick: bool) -> None:
    window = state.window

    def js(script: str) -> Any:
        return window.run_js(script)

    def wait(check: Any, what: str, timeout: float = 20.0) -> Any:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.02)
        raise TimeoutError(what)

    def status() -> Any:
        return js("document.querySelector('.status-badge')?.textContent ?? null")

    def ready() -> None:
        wait(lambda: status() == "Local service ready", f"ready dashboard (status {status()!r})")

    ready()
    state.mark("dashboard_ready")
    report["ready_epoch"] = time.time()
    report["timings_ms"] = dict(state.timings_ms)
    # Page-clock time, from navigation start to now (an upper bound: it includes this poll's delay).
    report["page_clock_at_ready_ms"] = js("performance.now()")
    report["first_contentful_paint_ms"] = js(
        "performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null"
    )
    report["settings"] = dict(state.settings)
    report["process_tree"] = _process_tree()
    if quick:
        return

    token = json.dumps(session.token)
    report["exposure"] = js(
        f"""({{ dom: document.documentElement.outerHTML.includes({token}), url: location.href.includes({token}),
        cookie: document.cookie, local: localStorage.length, session: sessionStorage.length,
        nativeFunctions: Object.keys(window.pywebview?.api ?? {{}}).length,
        resources: performance.getEntriesByType('resource').map((r) => r.name).some((n) => n.includes({token})) }})"""
    )
    origin = session.origin

    def attempt(name: str, script: str, settle: float = 1.2) -> None:
        before = js("location.href")
        js(script)
        time.sleep(settle)
        report.setdefault("attempts", {})[name] = {
            "stayed": js("location.href") == before,
            "app_present": js("!!document.querySelector('.app-shell')"),
            "blocked": dict(state.blocked),
        }

    attempt("remote_navigation", "location.href = 'https://example.com/'; true")
    attempt("api_navigation", f"location.href = '{origin}/api/v1/health/'; true")
    attempt("other_port", "location.href = 'http://127.0.0.1:9/'; true")
    attempt("file_navigation", "location.href = 'file:///C:/Windows/win.ini'; true")
    attempt("new_window", "window.open('https://example.com/'); true")
    attempt("new_window_same_origin", f"window.open('{origin}/'); true")
    attempt("external_scheme", "location.href = 'mailto:someone@example.invalid'; true")
    # With web messages disabled, a crafted dispatcher call must reach nothing.
    attempt(
        "bridge_message",
        "try { window.chrome.webview.postMessage(['__class__.__base__.__subclasses__', '[]', '1']) } catch (e) {} true",
    )
    js(
        """window.__probe = null; (async () => {
          const tryFetch = (u) => fetch(u).then((r) => r.status, () => 'blocked');
          window.__probe = { remote: await tryFetch('https://example.com/'),
            otherLoopback: await tryFetch('http://127.0.0.1:9/api/v1/health/'),
            api: await tryFetch('/api/v1/health/') };
        })(); true"""
    )
    report["probe"] = wait(lambda: js("window.__probe"), "fetch probe")

    report["file_dialog"] = _file_dialog_checks(js, wait, data)
    report["create_flow"] = _create_flow(state, js, wait, data, out)

    # Reload must keep working: the credential lives in the native layer.
    js("window.__stale = true; location.reload(); true")
    time.sleep(0.3)
    wait(lambda: js("!window.__stale && document.readyState === 'complete'"), "reload")
    ready()
    report["reload_ready"] = True

    js("location.hash = '#/settings'; true")
    report["diagnostics_shown"] = bool(wait(lambda: js("!!document.querySelector('.data-table')"), "diagnostics"))
    _capture(state, out / "desktop-settings.png")
    js("location.hash = '#/home'; true")
    time.sleep(0.5)
    _capture(state, out / "desktop-home.png")
    report["credentials_attached"] = state.credentials_attached
    report["webview_command_lines"], report["remote_connections"] = _webview_processes()


def _file_dialog_checks(js: Any, wait: Any, data: Path) -> dict[str, Any]:
    """Drives the real Windows open dialog with window messages: once cancelled, once choosing a Hindi-named file."""
    document = data.parent / "चुनी हुई फ़ाइलें" / "रिपोर्ट २०२६.docx"
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_bytes(b"synthetic")
    request = """window.__pick = null; fetch('/api/v1/documents/pick/', { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: '{}' })
        .then(async (r) => { window.__pick = { status: r.status, text: await r.text() }; }); true"""
    results: dict[str, Any] = {}
    for name, choice in (("cancel", None), ("choose", str(document))):
        js(request)
        dialog = wait(_find_dialog, "file dialog")
        time.sleep(0.8)
        _answer_dialog(dialog, choice)
        reply = wait(lambda: js("window.__pick"), f"picker reply ({name})")
        results[name] = {"status": reply["status"], "body": json.loads(reply["text"])}
        wait(lambda: not _find_dialog(), "dialog closed")
    results["folder_name_in_reply"] = document.parent.name in json.dumps(results, ensure_ascii=False)
    return results


def _create_flow(state: Any, js: Any, wait: Any, data: Path, out: Path) -> dict[str, Any]:
    """The product path since ADDENDUM-002: the Home tile starts an untitled document INSIDE the window. No save dialog
    comes first, no file exists yet and no separate editor window is started; the editor reports ready in the page."""
    button = "[...document.querySelectorAll('button')].find((b) => b.textContent === 'New Writer document')"
    folder = data.parent / "नया दस्तावेज़"
    js("location.hash = '#/home'; true")
    wait(lambda: js(f"!!{button}"), "create button")
    _capture(state, out / "desktop-home-engine.png")
    editor = data / "editor-profiles"
    started = time.monotonic()
    js(f"{button}.click(); true")
    try:
        wait(lambda: js("location.hash === '#/writer'"), "editing screen", 30)
        dialog_seen = False
        ready = None
        deadline = time.monotonic() + 150
        # "ready" is the Table button of Writer's own toolbar, enabled only when the document's editor is ready
        probe = (
            "(() => { const b = [...document.querySelectorAll('button')]"
            ".find((x) => x.textContent.includes('Table 3')); return !!b && !b.disabled; })()"
        )
        while time.monotonic() < deadline and ready is None:
            if _find_dialog():
                dialog_seen = True
            if js(probe):
                ready = round((time.monotonic() - started) * 1000)
            else:
                time.sleep(0.25)
        _capture(state, out / "desktop-home-created.png")
        return {
            "hash": js("location.hash"), "dialog_seen": dialog_seen, "editor_ready_ms": ready,
            "old_message_shown": bool(js("document.body.textContent.includes('separate window')")),
            "files_created": [p.name for p in folder.glob("*")] if folder.exists() else [],
        }
    finally:
        _kill_processes(editor)


def _using(profile: Path) -> list[Any]:
    # Every per-launch profile below this folder.
    needle = profile.as_uri().lower() + "/"
    found = []
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            found.append(process)
            try:
                found.extend(process.children(recursive=True))
            except psutil.Error:
                continue
    return found


def _editor_title(profile: Path, expected: str) -> str | None:
    import ctypes
    from ctypes import wintypes

    ids = {process.pid for process in _using(profile)}
    for handle, _, _ in _windows():
        owner = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in ids and ctypes.windll.user32.IsWindowVisible(wintypes.HWND(handle)):
            text = ctypes.create_unicode_buffer(512)
            ctypes.windll.user32.GetWindowTextW(wintypes.HWND(handle), text, 512)
            if expected in text.value:
                return text.value
    return None


def _kill_processes(profile: Path) -> None:
    """Test cleanup only: the product leaves the user's editor running."""
    processes = _using(profile)
    for process in processes:
        try:
            process.kill()
        except psutil.Error:
            continue
    psutil.wait_procs(processes, timeout=15)


def _windows(parent: int | None = None) -> list[tuple[int, str, int]]:
    """(handle, class name, control id) of top-level windows, or of a window's descendants."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[tuple[int, str, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        name = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(handle, name, 128)
        found.append((handle, name.value, user32.GetDlgCtrlID(handle)))
        return True

    if parent is None:
        user32.EnumWindows(visit, 0)
    else:
        user32.EnumChildWindows(wintypes.HWND(parent), visit, 0)
    return found


def _find_dialog() -> int | None:
    import ctypes
    from ctypes import wintypes

    for handle, name, _ in _windows():
        owner = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        visible = ctypes.windll.user32.IsWindowVisible(wintypes.HWND(handle))
        if name == "#32770" and owner.value == os.getpid() and visible:
            return handle
    return None


def _answer_dialog(dialog: int, path: str | None, suggested: str = "") -> None:
    """Cancels, or types `path` into the file name box and accepts only after reading it back.

    `suggested` is the name a save dialog proposes; it identifies the right box there. If the box cannot be
    identified or does not hold the typed path, the dialog is cancelled so that nothing is saved.
    """
    if path is not None:
        require_sandboxed(path)

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    def cancel() -> None:
        user32.PostMessageW(dialog, 0x0111, 2, 0)  # WM_COMMAND, IDCANCEL

    def read(handle: int) -> str:
        buffer = ctypes.create_unicode_buffer(2048)
        user32.SendMessageW(handle, 0x000D, 2048, ctypes.cast(buffer, ctypes.c_void_p))  # WM_GETTEXT
        return buffer.value

    if path is None:
        cancel()
        return
    require_sandboxed(path)
    boxes = [(handle, identifier) for handle, name, identifier in _windows(dialog) if name == "Edit"]
    if suggested:
        stem = Path(suggested).stem
        matches = [handle for handle, _ in boxes if read(handle) in (suggested, stem)]
    else:
        matches = [handle for handle, identifier in boxes if identifier == 1148]
    if len(matches) != 1:
        found = [(identifier, read(handle)) for handle, identifier in boxes]
        cancel()
        raise RuntimeError(f"file name box not identified: {found}")
    # Typed like a user: the current save dialog shows text set with WM_SETTEXT but saves the old name.
    user32.SendMessageW(matches[0], 0x00B1, 0, ctypes.c_void_p(-1))  # EM_SETSEL: select everything
    units = path.encode("utf-16-le")
    for index in range(0, len(units), 2):
        unit = int.from_bytes(units[index : index + 2], "little")
        user32.SendMessageW(matches[0], 0x0102, unit, None)  # WM_CHAR
    time.sleep(0.3)
    if read(matches[0]) != path:
        cancel()
        raise RuntimeError("the file name was not accepted by the dialog")
    user32.PostMessageW(dialog, 0x0111, 1, 0)  # WM_COMMAND, IDOK


def _capture(state: Any, target: Path) -> None:
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
    from System import Action
    from System.IO import FileMode, FileStream

    holder: dict[str, Any] = {}

    def begin() -> None:
        holder["stream"] = FileStream(str(target), FileMode.Create)
        holder["task"] = state.control.CoreWebView2.CapturePreviewAsync(
            CoreWebView2CapturePreviewImageFormat.Png, holder["stream"]
        )

    state.control.Invoke(Action(begin))
    deadline = time.monotonic() + 10
    while not holder["task"].IsCompleted and time.monotonic() < deadline:
        time.sleep(0.05)
    state.control.Invoke(Action(lambda: holder["stream"].Close()))


def _process_tree() -> list[dict[str, Any]]:
    root = psutil.Process()
    rows = []
    for process in [root, *root.children(recursive=True)]:
        try:
            memory = process.memory_full_info()
            rows.append({"name": process.name(), "rss": memory.rss, "uss": memory.uss, "pid": process.pid})
        except psutil.Error:
            rows.append({"name": "unreadable", "rss": None, "uss": None, "pid": process.pid})
    return rows


def _webview_processes() -> tuple[list[str], list[str]]:
    """Command lines, and a one-moment sample of non-loopback sockets. A sample is not a network capture."""
    lines, remote = [], []
    for process in psutil.Process().children(recursive=True):
        try:
            if process.name().lower() != "msedgewebview2.exe":
                continue
            lines.append(" ".join(process.cmdline()))
            for connection in process.net_connections(kind="inet"):
                if connection.raddr and not connection.raddr.ip.startswith(("127.", "::1")):
                    remote.append(f"{connection.raddr.ip}:{connection.raddr.port}")
        except psutil.Error:
            continue
    return lines, remote


if __name__ == "__main__":
    sys.exit(main())
