"""The real window of the Mac application: its own title bar buttons work. A small window appears for a moment."""

import json
import subprocess
import sys
import unittest

_PROGRAM = """
import json, threading, time
import webview
from PyObjCTools import AppHelper
from ioai_launcher.macos import TITLE, WINDOW_OPTIONS
window = webview.create_window(TITLE, html="<p>test</p>", **WINDOW_OPTIONS)
found = {}
finished = threading.Event()

def on_main(work):
    done = threading.Event()
    def run():
        try:
            work()
        finally:
            done.set()
    AppHelper.callAfter(run)
    done.wait(10)

def settled(check):
    for _ in range(60):
        value = []
        on_main(lambda: value.append(bool(check())))
        if value and value[0]:
            return True
        time.sleep(0.1)
    return False

def look():
    window.events.shown.wait(15)
    time.sleep(0.5)  # the first drawing
    native = window.native
    size = lambda: (native.frame().size.width, native.frame().size.height)
    # 0 close, 1 minimise, 2 zoom
    on_main(lambda: found.update(title=str(native.title()), enabled=[
        native.standardWindowButton_(number) is not None and bool(native.standardWindowButton_(number).isEnabled())
        for number in (0, 1, 2)]))
    before = []
    on_main(lambda: before.append(size()))
    on_main(lambda: native.standardWindowButton_(1).performClick_(None))
    found["minimised"] = settled(lambda: native.isMiniaturized())
    on_main(lambda: native.deminiaturize_(None))
    found["restored"] = settled(lambda: not native.isMiniaturized())
    on_main(lambda: native.zoom_(None))
    found["zoomed"] = settled(lambda: size() != before[0])
    time.sleep(1)  # the zoom movement ends before the next click
    closed = threading.Event()
    window.events.closed += closed.set
    on_main(lambda: native.standardWindowButton_(0).performClick_(None))
    found["closed"] = closed.wait(8)
    finished.set()

webview.start(look, gui="cocoa", private_mode=True, http_server=False)
finished.wait(10)  # the window loop can end before the last result is noted
print(json.dumps(found))
"""


@unittest.skipUnless(sys.platform == "darwin", "the Mac window")
class WindowControlTests(unittest.TestCase):
    def test_the_title_bar_buttons_minimise_zoom_and_close(self):
        result = subprocess.run([sys.executable, "-c", _PROGRAM], capture_output=True, text=True, timeout=50)  # noqa: S603
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        found = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(found, {"title": "Innovative Office AI", "enabled": [True, True, True], "minimised": True,
                                 "restored": True, "zoomed": True, "closed": True})


if __name__ == "__main__":
    unittest.main()
