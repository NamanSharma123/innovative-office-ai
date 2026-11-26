"""PyInstaller compatibility probe (not the product launcher or an installer).

Exercises the real backend on Waitress, a spawn-context multiprocessing worker, native extensions and,
unless --no-window is given, a pywebview window. Prints one JSON line; exit 0 only if all checks pass.
"""
import json
import multiprocessing
import os
import sys
import threading
import time
import urllib.request

STARTED_NS = time.perf_counter_ns()


def worker(queue) -> None:
    import docx
    import lxml.etree

    document = docx.Document()
    document.add_paragraph("worker")
    queue.put({"pid": os.getpid(), "lxml": ".".join(map(str, lxml.etree.LIBXML_VERSION)),
               "paragraphs": len(document.paragraphs)})


def main() -> int:
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    from django.core.wsgi import get_wsgi_application
    from waitress.server import create_server

    from core import runtime

    result: dict[str, object] = {"frozen": bool(getattr(sys, "frozen", False)), "python": sys.version.split()[0]}
    server = create_server(get_wsgi_application(), host="127.0.0.1", port=0, threads=2)
    session = runtime.Session(port=int(server.effective_port), token=runtime.new_token())
    runtime.configure(session)
    threading.Thread(target=server.run, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(f"{session.origin}/api/v1/health/",
                                     headers={"Authorization": f"Bearer {session.token}"})
    with opener.open(request, timeout=15) as response:
        result["health"] = json.load(response).get("status") == "ok"
    result["entry_to_health_ms"] = round((time.perf_counter_ns() - STARTED_NS) / 1e6)
    try:
        opener.open(f"{session.origin}/api/v1/health/", timeout=15)
        result["unauthenticated_rejected"] = False
    except urllib.error.HTTPError as error:
        result["unauthenticated_rejected"] = error.code == 401

    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    process = context.Process(target=worker, args=(queue,))
    process.start()
    child = queue.get(timeout=60)
    process.join(timeout=30)
    result["multiprocessing"] = process.exitcode == 0 and child["pid"] != os.getpid() and child["paragraphs"] == 1
    result["libxml2"] = child["lxml"]

    import clr  # noqa: F401
    import psutil
    from System import Environment

    result["clr"] = str(Environment.Version)
    result["rss_mb"] = round(psutil.Process().memory_info().rss / 1048576, 1)

    if "--no-window" not in sys.argv:
        import webview

        loaded = threading.Event()
        window = webview.create_window("Package probe", html="<p id='m'>packaged</p>", width=360, height=200)
        seen: dict[str, object] = {}

        def on_loaded() -> None:
            try:
                seen["text"] = window.evaluate_js("document.getElementById('m').textContent")
            finally:
                loaded.set()
                window.destroy()

        def watchdog() -> None:
            if not loaded.wait(40):
                window.destroy()

        window.events.loaded += on_loaded
        webview.start(watchdog, gui="edgechromium", private_mode=True, debug=False)
        result["window"] = seen.get("text") == "packaged"

    server.close()
    result["leftover_children"] = len(multiprocessing.active_children())
    result["entry_to_done_ms"] = round((time.perf_counter_ns() - STARTED_NS) / 1e6)
    print(json.dumps(result), flush=True)
    passed = all(result[key] for key in ("health", "unauthenticated_rejected", "multiprocessing"))
    return 0 if passed and result.get("window", True) else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
