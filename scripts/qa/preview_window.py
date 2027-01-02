"""Hosted source-window probe. No bridge, CLI hook or inspector ships in the archive."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop")]
UI = ROOT / "apps/frontend/dist"
PROBE = """(() => {
 if (document.querySelector('.status-badge')?.textContent !== 'Local service ready') return 'waiting';
 if (document.querySelector('main .settings-index')) return 'settings';
 if (location.hash === '#/formula') {
   const output = document.querySelector('.formula-result code');
   if (output) {
     if (output.textContent !== '=SUM(B2:B50)') return 'incorrect';
     document.querySelector('a[href="#/settings"]').click();
     return 'formula';
   }
   const build = Array.from(document.querySelectorAll('button')).find(b => b.innerText.trim()==='Build formula');
   if (build && !build.disabled && !build.dataset.sent) {
     build.dataset.sent = 'true';
     build.click();
   }
   return 'calculating';
 }
 const link = document.querySelector('a[href="#/formula"]');
 if (link && location.hash !== '#/settings') link.click();
 return 'home';
})()"""


def check(directory: Path) -> None:
    from ioai_launcher.app_dirs import configured_directory

    profile = configured_directory(str(directory), dict(os.environ))
    seen = set()
    deadline = time.monotonic() + 60

    def finished(value: str) -> bool:
        if value not in seen:
            print("Native view", value, flush=True)
            seen.add(value)
        return value == "settings" or time.monotonic() > deadline

    if sys.platform == "win32":
        from ioai_launcher import shell

        def inspect(state: Any, session: Any) -> None:
            try:
                while not finished(state.window.run_js(PROBE)):
                    time.sleep(0.25)
            finally:
                state.window.destroy()

        code, reason = shell.run_desktop(profile, UI, inspector=inspect)
    else:
        from ioai_launcher import linux_window

        factory = linux_window._guarded_view

        def observed(gtk: Any, soup: Any, session: Any, state: Any) -> Any:
            class Checked(factory(gtk, soup, session, state)):
                def on_load_finish(self, view: Any, status: Any) -> None:
                    super().on_load_finish(view, status)
                    if state["loaded"] and status == gtk.webkit.LoadEvent.FINISHED:
                        gtk.glib.timeout_add(250, self.probe)

                def probe(self) -> bool:
                    self.webview.evaluate_javascript(PROBE, -1, None, None, None, self.result, None)
                    return False

                def result(self, view: Any, result: Any, *_: Any) -> None:
                    if finished(view.evaluate_javascript_finish(result).to_string()):
                        self.window.close()
                    else:
                        gtk.glib.timeout_add(250, self.probe)

            return Checked

        linux_window._guarded_view = observed
        code, reason = linux_window.run_desktop(profile, UI)
    if code or not {"home", "formula", "settings"} <= seen:
        raise RuntimeError(f"Native verification failed ({code}, {reason})")
    print("Native navigation and clean shutdown passed")


if __name__ == "__main__":
    from core.local_network import install
    from core.logging_config import show_problems

    install()
    show_problems()
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    import django

    django.setup()
    if sys.platform.startswith("linux") and sys.argv[1:] == ["--gtk-child"]:
        os.umask(0o077)
        check(Path.home() / ".ioai-gtk-preview")
    else:
        with tempfile.TemporaryDirectory(dir=Path.home().resolve()) as root:
            if sys.platform.startswith("linux"):
                from core import app_settings

                profile = Path(root) / ".ioai-gtk-preview"
                # Mesa may keep writing its shader cache after the last GTK window closes.
                # Keep graphics caches out of the disposable home used for profile assertions.
                cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
                env = dict(os.environ, HOME=root, XDG_CACHE_HOME=cache, MESA_SHADER_CACHE_DISABLE="true")
                for attempt in range(2):
                    subprocess.run(  # noqa: S603 - fixed QA script in disposable home
                        [sys.executable, __file__, "--gtk-child"], env=env,
                        check=True, timeout=80,
                    )
                    if attempt == 0:
                        app_settings.save(profile, app_settings.AppSettings(theme="dark"))
                    elif app_settings.load(profile).theme != "dark":
                        raise RuntimeError("GTK preferences lost on restart")
                print("GTK private preview profile survived native restart")
            else:
                check(Path(root) / "desktop")
