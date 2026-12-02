"""EXPERIMENT ONLY. Which process requests a linked video, and through which Windows components?

  python scripts/experiments/video_attribution.py <report-folder>

Opens one synthetic PPTX with a linked video in the visible editor with the shipped hardened profile and, while it
runs, records: the process that owns each TCP connection to a loopback test server, the media-related modules
loaded in each LibreOffice process, and the request headers. Loopback only; synthetic files in a temp folder.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests"), str(ROOT / "tests/engine")]
import personal_guard  # noqa: E402

personal_guard.install()
import psutil  # noqa: E402
from editor_probe import Endpoint, processes_under, stop_all, wait_for_window  # noqa: E402
from link_fixtures import pptx_media  # noqa: E402
from test_editor_security import open_visibly  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.profile import SETTINGS  # noqa: E402

MEDIA = ("mf", "wmvcore", "wmasf", "winhttp", "wininet", "dnsapi", "mswsock", "avmedia", "qasf")


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    endpoint = Endpoint()
    port = int(endpoint.url.rsplit(":", 1)[1])
    work = ensure_private_directory(Path(tempfile.mkdtemp(prefix="ioai-video-")) / "w")
    document = pptx_media(work, f"{endpoint.url}/attrib")
    profile = open_visibly(work, document, SETTINGS, False)
    owners: dict[str, int] = {}
    modules: dict[str, set[str]] = {}
    try:
        wait_for_window(profile, document.stem, 40)
        end = time.monotonic() + 12
        while time.monotonic() < end:
            for process in processes_under(profile):
                try:
                    modules.setdefault(f"{process.name()}:{process.pid}", set()).update(
                        Path(m.path).name.lower() for m in process.memory_maps()
                        if any(Path(m.path).name.lower().startswith(p) for p in MEDIA)
                    )
                except psutil.Error:
                    continue
            for connection in psutil.net_connections("tcp"):
                if connection.raddr and connection.raddr.port == port and connection.pid:
                    try:
                        key = f"{psutil.Process(connection.pid).name()}:{connection.pid}"
                    except psutil.Error:
                        key = f"unknown:{connection.pid}"
                    owners[key] = owners.get(key, 0) + 1
            time.sleep(0.05)
    finally:
        stop_all(profile)
    report = {
        "requests": [{"method": r["method"], "agent": r["agent"]} for r in endpoint.requests],
        "client_process_of_tcp_connections_to_the_test_server": owners,
        "media_related_modules_loaded": {k: sorted(v) for k, v in modules.items()},
    }
    endpoint.close()
    (out / "attribution.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
