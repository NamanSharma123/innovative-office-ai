"""Clicks through the REAL desktop window and records what each feature does. Developer tool; never packaged.

    $env:PYTHONPATH = "apps\\backend;apps\\desktop"
    .venv\\Scripts\\python.exe scripts\\qa\\desktop_audit.py <report folder>

It uses a new data folder below the temporary folder and removes it afterwards. Nothing is faked: the network check is
the real one, so features that need protection show their real refusal. The window is opened twice.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]

# Helpers inside the page. `fill` goes through the native setter so that React sees the change.
PAGE = """
window.qa = {
  all: (s) => Array.from(document.querySelectorAll(s)),
  button: (t) => qa.all('button').find((b) => b.textContent.trim() === t || b.getAttribute('aria-label') === t),
  click: (t) => { const b = qa.button(t); if (!b || b.disabled) return false; b.click(); return true; },
  field: (t) => { const l = qa.all('label').find((x) => x.textContent.trim().startsWith(t));
                  return l && l.querySelector('input,textarea,select'); },
  fill: (t, v) => { const e = qa.field(t); if (!e) return false;
    const p = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement
      : e.tagName === 'SELECT' ? HTMLSelectElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(p.prototype, 'value').set.call(e, v);
    e.dispatchEvent(new Event(e.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true })); return true; },
  text: () => document.querySelector('main').innerText,
}; true
"""


def locker_round_trip(js: Any, wait: Any, work: Path, check: Any) -> None:
    """Lock and unlock through the real window. Only the two operating system dialogs are replaced by a script."""
    from core import document_views

    source = work / "secret-letter.txt"
    source.write_bytes("एक निजी पत्र".encode() * 100)
    locked, opened = work / "secret-letter.ioailock", work / "opened.txt"
    document_views.set_any_picker(lambda: str(source))
    document_views.set_save_picker(lambda suffix: str(locked))
    panel = "qa.button('Choose a file to lock').closest('.panel')"
    status = "document.querySelector('input[name=locker]').closest('.panel').querySelector('[role=status]').textContent"
    check("locker_offered", js(f"!!{panel}"))
    js("qa.click('Choose a file to lock'); true")
    wait(lambda: js("qa.text().includes('secret-letter.txt')"), "chosen file")
    js("qa.fill('Password', 'correct horse battery'); qa.fill('Password again', 'correct horse battery'); true")
    wait(lambda: js("qa.click('Save locked copy')"), "lock button")
    wait(lambda: js(f"{status}.startsWith('Saved')"), "locked", 60)
    check("locker_encrypts", locked.is_file() and "निजी".encode() not in locked.read_bytes() and source.is_file())
    document_views.set_any_picker(lambda: str(locked))
    document_views.set_save_picker(lambda suffix: str(opened))
    js("qa.all('input[name=locker]')[1].click()")
    wait(lambda: js("qa.click('Choose a locked file')"), "unlock mode")
    wait(lambda: js("qa.text().includes('secret-letter.ioailock')"), "chosen locked file")
    js("qa.fill('Password', 'wrong horse battery'); true")
    wait(lambda: js("qa.click('Save unlocked copy')"), "unlock button")
    wait(lambda: js(f"{status}.includes('password is wrong')"), "wrong password", 60)
    check("locker_wrong_password_saves_nothing", not opened.exists())
    js("qa.fill('Password', 'correct horse battery'); true")
    wait(lambda: js("qa.click('Save unlocked copy')"), "unlock button")
    wait(lambda: js(f"{status}.startsWith('Saved')"), "unlocked", 60)
    check("locker_round_trip", opened.read_bytes() == source.read_bytes())


def offline_round_trip(js: Any, wait: Any, go: Any, work: Path, check: Any) -> None:
    """First the product as it is (no key), then licence and model import with a key made here and discarded.
    The window, service and verification are real; the trusted key and the file dialog are replaced."""
    import base64
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from core import document_views, signed

    go("settings", "Settings")
    wait(lambda: js("qa.text().includes('Installation ID')"), "licence panel", 40)
    check("licence_without_key_refuses", js(
        "qa.text().includes('no trusted signing key') && qa.button('Import licence').disabled"))
    key = Ed25519PrivateKey.generate()

    def sealed(path: Path, purpose: str, body: Any) -> Path:
        payload = json.dumps(body).encode()
        path.write_text(json.dumps({
            "format": 1, "key_id": "audit", "payload": base64.b64encode(payload).decode(),
            "signature": base64.b64encode(key.sign(signed.message(purpose, payload))).decode(),
        }), encoding="utf-8")
        return path

    pack = work / "pack"
    (pack / "files").mkdir(parents=True)
    (pack / "files" / "part.bin").write_bytes(b"not a model")
    licence = sealed(work / "audit.ioailicense", "license", {
        "product": "innovative-office-ai", "license_id": "AUDIT", "customer": "Audit", "edition": "test",
        "features": ["translation"], "issued": "2020-01-01", "expires": None, "installation_id": None,
    })
    manifest = sealed(pack / "audit.ioaimanifest", "model-pack", {
        "product": "innovative-office-ai", "version": "1.0.0", "sequence": 1, "min_version": "0.0.0",
        "files": [{"name": "part.bin", "size": 11, "sha256": hashlib.sha256(b"not a model").hexdigest()}],
        "model": {"id": "audit-pack", "name": "Audit placeholder", "task": "translation", "languages": ["en", "hi"],
                  "ram_mb": 1, "license": "test only"},
    })
    before = signed.TRUSTED_KEYS
    signed.TRUSTED_KEYS = {"audit": key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)}
    try:
        document_views.set_signed_picker(lambda suffix: str(licence))
        go("home", "Home")
        go("settings", "Settings")
        wait(lambda: js("qa.click('Import licence')"), "import button")
        wait(lambda: js("qa.text().includes('Licence accepted.')"), "licence accepted", 40)
        wait(lambda: js("qa.text().includes('Audit (test)')"), "licence shown")
        check("licence_imported_with_test_key", True)
        document_views.set_signed_picker(lambda suffix: str(manifest))
        go("ai", "AI Assistant")
        wait(lambda: js("qa.click('Import model pack')"), "model button")
        wait(lambda: js("qa.text().includes('Audit placeholder 1.0.0')"), "model listed", 40)
        check("model_pack_imported_with_test_key", js("qa.text().includes('cannot run in this build')"))
        wait(lambda: js("qa.click('Remove Audit placeholder')"), "remove")
        wait(lambda: js("qa.text().includes('No model packs are installed.')"), "removed", 40)
        check("model_pack_removed", True)
    finally:
        signed.TRUSTED_KEYS = before
        document_views.set_signed_picker(None)


def run_window(number: int, work: Path, report: Path) -> None:
    """One application launch, in its own process as a real restart is; writes its results to `report`."""
    data = work / "data"
    django.setup()
    from ioai_launcher.shell import run_desktop

    results: dict[str, dict[str, Any]] = {}

    def check(name: str, passed: bool, detail: str = "") -> None:
        results[name] = {"passed": bool(passed), "detail": detail[:1500]}

    def session_one(js: Any, wait: Any, go: Any) -> None:
        check("dashboard_connected", True, "status badge reached 'Local service ready'")
        go("home", "Home")
        home = wait(lambda: js("!qa.text().includes('Checking for') && qa.text()"), "editor check on home", 60)
        blocked = "Blocked for security" in home and "Needs LibreOffice" not in home
        check("home_states_real_restriction", blocked, home[:300])
        check("home_new_document_enabled", js("!!qa.button('Create') && !qa.button('Create').disabled"), home)
        go("settings", "Settings")
        wait(lambda: js("qa.text().includes('Free space on this drive')"), "storage report", 40)
        check("storage_report", js("qa.all('.data-table th[scope=row]').length >= 7"), "seven categories listed")
        check("storage_nothing_to_clean_on_new_data", js("qa.text().includes('There is nothing to clean up.')"))
        # An old temporary file, so that the real cleanup has something to remove.
        old = data / "tmp" / "job-audit" / "left.bin"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"x" * 4096)
        for item in (old, old.parent):
            old_time = time.time() - 7 * 86400
            os.utime(item, (old_time, old_time))
        js("qa.click('Measure again')")
        wait(lambda: js("!!qa.button('Clean up')"), "something to clean")
        js("qa.click('Clean up')")
        wait(lambda: js("!!qa.button('Remove now')"), "confirmation")
        check("storage_cleanup_asks_first", old.exists())
        js("qa.click('Remove now')")
        wait(lambda: js("qa.text().includes('Cleanup finished.')"), "cleanup")
        check("storage_cleanup_removes", not old.exists())
        js("qa.fill('Keep unused files for', '72') && qa.click('Save limits')")
        wait(lambda: js("qa.text().includes('Saved.')"), "limits saved")
        js("qa.all('input[name=theme]')[2].click()")
        wait(lambda: js("document.documentElement.dataset.theme === 'dark' && "
                        "qa.text().includes('This choice is saved.')"), "theme saved")
        check("settings_saved", (data / "settings.json").is_file())
        js("qa.click('Back up application data')")
        wait(lambda: js("qa.text().includes('Backup started.')"), "backup started")
        go("macros", "Macro Manager")
        check("macro_security_center", js("qa.text().includes('Macro security')"))
        go("jobs", "Jobs")
        check("backup_job_completes", bool(wait(lambda: js("qa.text().includes('Completed')"), "backup job", 40)))
        check("backup_file_written", any((data / "backups").iterdir()))
        go("templates", "Templates")
        wait(lambda: js("!!qa.field('Template')"), "templates")
        js("qa.fill('Template', 'invoice')")
        wait(lambda: js("!!qa.field('Invoice number')"), "invoice fields")
        js("qa.fill('Invoice number', '७ / 2026'); qa.fill('Items', 'काग़ज़ 2 x 50')")
        preview = wait(lambda: js("document.querySelector('[aria-label=Preview]').innerText.includes('काग़ज़') && "
                                  "document.querySelector('[aria-label=Preview]').innerText"), "preview")
        check("template_preview_hindi", "Invoice ७ / 2026" in preview, preview)
        text = wait(lambda: js("!qa.text().includes('Checking for') && qa.text()"), "editor check on templates", 60)
        can_save = js("!!qa.button('Save template as Word document')")
        check("template_save_offered", can_save, "" if can_save else text[-300:])
        # Two synthetic entries, to exercise the list controls.
        from jobs.recent import record_opened

        for name in ("one.docx", "दो.docx"):
            (work / name).write_bytes(b"kept")
            record_opened(work / name)
        go("home", "Home")
        go("recent", "Recent")
        wait(lambda: js("qa.text().includes('दो.docx')"), "recent entries")
        js("qa.click('Remove दो.docx from the list')")
        wait(lambda: js("!qa.text().includes('दो.docx')"), "entry removed")
        js("qa.click('Clear the list')")
        wait(lambda: js("!!qa.button('Clear now')"), "clear confirmation")
        js("qa.click('Clear now')")
        wait(lambda: js("qa.text().includes('No recent files to show')"), "list cleared")
        check("recent_remove_and_clear", (work / "one.docx").read_bytes() == b"kept", "files untouched")
        check("open_existing_offered", js("qa.all('button').some((b) => b.textContent.trim() === 'Open')"))
        settled = "!qa.text().includes('Checking the protected area') && qa.text()"
        go("pdf", "PDF Studio")
        shown = wait(lambda: js(settled), "PDF Studio", 60)
        check("pdf_accepts_user_files", js("!!qa.button('Choose a PDF file') || !!qa.button('Add a PDF file')"), shown)
        go("ocr", "Document OCR")
        shown = wait(lambda: js(settled), "Document OCR", 60)
        check("ocr_accepts_user_files", js("!!qa.button('Choose a picture')"), shown[:300])
        go("locker", "Secure Locker")
        locker_round_trip(js, wait, work, check)
        offline_round_trip(js, wait, go, work, check)
        for route, title in (("home", "Home"), ("ai", "AI Assistant"), ("translator", "Translator")):
            go(route, title)
            wording = "planned|not available in this build|cannot run in this build|files are not installed"
            stated = wait(lambda wording=wording: js(f"/{wording}/i.test(qa.text())"), f"{route} wording", 30)
            check(f"{route}_screen_states_not_available", stated, js("qa.text()")[:200])

    def session_two(js: Any, wait: Any, go: Any) -> None:
        wait(lambda: js("document.documentElement.dataset.theme === 'dark'"), "saved theme after restart")
        go("settings", "Settings")
        hours = wait(lambda: js("qa.field('Keep unused files for')?.value"), "saved limit")
        check("settings_survive_restart", hours == "72", f"hours={hours}, theme dark")

    script = session_one if number == 1 else session_two
    error: list[str] = []

    def inspect(state: Any, session: Any) -> None:
        window = state.window

        def js(code: str) -> Any:
            return window.run_js(code)

        def wait(probe: Any, what: str, timeout: float = 25.0) -> Any:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                value = probe()
                if value:
                    return value
                time.sleep(0.05)
            raise TimeoutError(what)

        def go(route: str, title: str) -> None:
            js(f"location.hash = '#/{route}'; true")
            wait(lambda: js(f"document.querySelector('h1')?.textContent === '{title}'"), f"{title} screen")

        try:
            wait(lambda: js("document.querySelector('.status-badge')?.textContent === 'Local service ready'"),
                 "ready", 60)
            js(PAGE)
            script(js, wait, go)
        except Exception as failure:  # recorded, and the audit exits 1
            error.append(f"{type(failure).__name__}: {failure}".replace(session.token, "[token]"))
        finally:
            state.window.destroy()

    code, startup_failure = run_desktop(data, ROOT / "apps" / "frontend" / "dist", inspector=inspect)
    check(f"window_{number}_opened_and_closed_cleanly", code == 0 and startup_failure is None,
          f"code={code} failure={startup_failure}")
    if error:
        check(f"session_{number}_completed", False, error[0])
    report.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="ioai-audit-"))
    results: dict[str, dict[str, Any]] = {}
    for number in (1, 2):
        report = work / f"window-{number}.json"
        command = [sys.executable, __file__, "--window", str(number), str(work), str(report)]
        try:
            subprocess.run(command, timeout=240, check=False)  # noqa: S603 - this script with its own arguments
        except subprocess.TimeoutExpired:
            results[f"session_{number}_completed"] = {"passed": False, "detail": "no result within 240 s"}
        if report.is_file():
            results.update(json.loads(report.read_text(encoding="utf-8")))
        else:
            results.setdefault(f"session_{number}_completed", {"passed": False, "detail": "no report written"})
        if any(name.startswith("session_") for name in results):
            break
    (out / "desktop-audit.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, result in results.items():
        print(f"{'PASS' if result['passed'] else 'NO  '} {name}")
        if not result["passed"]:
            print("     ", result["detail"].replace("\n", " "))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if all(not name.startswith("session_") for name in results) else 1


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "--window":
        run_window(int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        sys.exit(main())
