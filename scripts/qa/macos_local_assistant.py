"""Opt-in ARM64 acceptance with real local models, packaged parser and disposable history."""
import os
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

import django


def run(root: Path) -> None:
    from engine import assistant_history
    from engine.assistant_service import AssistantService
    from jobs.registry import JobContext, JobStopped

    model = Path(os.environ["IOAI_TEST_MODELS"]).resolve(strict=True)
    history = assistant_history.History(root / "history")
    service = AssistantService(root / "work", model, history)
    state = service.state()
    if state["problem"] or any(m["status"] != "ready" for m in state["models"]):
        raise RuntimeError(state["problem"] or "missing model")
    print("PASS pinned models and parser isolation", flush=True)
    fixture = root / "note.txt"
    fixture.write_text("The project code is PINE42.", encoding="utf-8")
    handler = service.job_kind().handler
    if handler is None:
        raise RuntimeError("handler unavailable")
    for model_id in ("standard", "lite", "cancel"):
        uid = history.new_id()
        ref = secrets.token_hex(16)
        context = JobContext(ref, {"content": ref}, threading.Event(), lambda: False, lambda _: None)
        service._pending[ref] = {
            "task": "ask", "language": "en", "text": "What is the project code?",
            "conversation": uid, "attachment": service.attach(fixture)["id"],
            "model": "lite" if model_id == "cancel" else model_id,
        }
        if model_id == "cancel":
            threading.Timer(0.2, context.stop.set).start()
        # Wait for the normal admission threshold. Never change memory accounting.
        from core import memory_budget
        from engine.assistant_models import SPECS

        until = time.monotonic() + 300
        while not memory_budget.fits(SPECS[service._pending[ref]["model"]].need_bytes, memory_budget.snapshot()):
            if time.monotonic() > until:
                raise RuntimeError("insufficient available memory")
            time.sleep(2)
        start = time.monotonic()
        try:
            handler(context)
        except JobStopped:
            if model_id != "cancel":
                raise
            print("PASS cancellation", flush=True)
            continue
        response = service.output(ref)
        if not response or response["model"] != model_id or "PINE42" not in response["text"]:
            raise RuntimeError("unexpected answer")
        if not response["saved"] or not history.read(uid):
            raise RuntimeError("history unavailable")
        target = history.folder / f"{uid}.bin"
        data = target.read_bytes()
        if b"PINE42" in data or b"project code" in data:
            raise RuntimeError("history was readable")
        target.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        if history.read(uid) is not None or history.append(uid, {"user": "new"}):
            raise RuntimeError("damaged history accepted")
        print("PASS", model_id, "answer, Keychain round trip and tamper rejection", round(time.monotonic()-start, 2),
              flush=True)
    if list(service.temp_root.glob("assistant-*")):
        raise RuntimeError("temporary data left behind")


if __name__ == "__main__":
    import Security

    from core.local_network import install
    from engine import assistant_history

    install()
    os.umask(0o077)
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    django.setup()
    contents = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True) / "Contents"
    sys.frozen = True
    sys._MEIPASS = str(contents / "Frameworks")
    sys.executable = str(contents / "MacOS/Innovative Office AI")
    service_name = "com.innovativeofficeai.test." + secrets.token_hex(16)
    assistant_history._MAC_SERVICE = service_name
    try:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder).resolve())
    finally:
        Security.SecItemDelete({Security.kSecClass: Security.kSecClassGenericPassword,
                                Security.kSecAttrService: service_name})
