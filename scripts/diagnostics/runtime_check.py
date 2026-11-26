"""P1-01 runtime compatibility probe: Django + DRF on Waitress (loopback) and a real pywebview window.

Usage: python runtime_check.py [--no-window]. Exit 0 only if every attempted check passes.
"""
import json
import multiprocessing
import platform
import sys
import threading
import urllib.request


def make_app():
    import django
    from django.conf import settings

    if not settings.configured:
        settings.configure(DEBUG=False, ALLOWED_HOSTS=["127.0.0.1"], ROOT_URLCONF=__name__,
                           SECRET_KEY="probe-only-not-a-product-secret", INSTALLED_APPS=["rest_framework"],
                           REST_FRAMEWORK={"DEFAULT_AUTHENTICATION_CLASSES": [], "UNAUTHENTICATED_USER": None})
        django.setup()
    from django.core.wsgi import get_wsgi_application
    from django.http import HttpResponse
    from django.urls import path
    from rest_framework.decorators import api_view
    from rest_framework.response import Response

    @api_view(["GET"])
    def probe(request):
        return Response({"ok": True})

    def page(request):
        return HttpResponse("<!doctype html><title>probe</title><p id='m'>loopback-ok</p>")

    globals()["urlpatterns"] = [path("api", probe), path("", page)]
    return get_wsgi_application()


def main() -> int:
    from waitress.server import create_server

    result: dict[str, object] = {"python": platform.python_version()}
    server = create_server(make_app(), host="127.0.0.1", port=0, threads=2)
    port = server.effective_port
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"{base}/api", timeout=10) as response:
        result["django_drf_waitress"] = json.load(response) == {"ok": True}

    import clr  # noqa: F401  (pythonnet)
    from System import Environment

    result["pythonnet_clr"] = str(Environment.Version)

    if "--no-window" not in sys.argv:
        import webview

        seen: dict[str, object] = {}
        window = webview.create_window("Innovative Office AI runtime probe", f"{base}/", width=420, height=240)
        done = threading.Event()

        def on_loaded():
            try:
                seen["text"] = window.evaluate_js("document.getElementById('m').textContent")
            finally:
                done.set()
                window.destroy()

        def watchdog():
            if not done.wait(40):
                window.destroy()

        window.events.loaded += on_loaded
        webview.start(watchdog, gui="edgechromium", private_mode=True, debug=False)
        result["pywebview_window"] = seen.get("text") == "loopback-ok"
        result["pywebview_renderer"] = str(webview.renderer)

    import docx  # noqa: F401
    import prometheus_client  # noqa: F401
    import psutil

    result["psutil_rss_mb"] = round(psutil.Process().memory_info().rss / 1048576, 1)
    server.close()
    print(json.dumps(result))
    passed = result["django_drf_waitress"] and result.get("pywebview_window", True)
    return 0 if passed else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
