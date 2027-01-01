"""Developer step for Linux: starts the closed-in office engine once for each kind and shows what it says.

    python scripts/dev/diagnose_linux_office.py <folder of fetch_office_engine.py>

The product throws the engine's error output away, because it can quote a document. Generated text only here. Ends with
0 only if all three kinds drew a page.
"""

import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from engine import linux_bundle  # noqa: E402
from engine import mac_documents as office  # noqa: E402


def main() -> int:
    helper, engine = linux_bundle.packaged(Path(sys.argv[1]).resolve(strict=True))
    linux_bundle.verify_engine(engine)
    passed = True
    for index, kind in enumerate(office.KINDS):
        with tempfile.TemporaryDirectory() as raw, socket.create_server(("127.0.0.1", 0)) as server:
            root = Path(raw).resolve()
            (root / "canary").write_bytes(b"private")
            job = root / "job"
            job.mkdir(mode=0o700)
            office._source(job, kind, "Title\nReport\nहिन्दी", "plain")
            command, environment = office.launch(helper, engine, job, server.getsockname()[1], index, 0, "pdf")
            started = time.monotonic()
            done = subprocess.run(command, cwd=job, env=environment, stdin=subprocess.DEVNULL,  # noqa: S603
                                  capture_output=True, text=True, errors="replace", timeout=90, check=False)
            files = sorted(path.name for path in job.iterdir())
            print(f"== {kind}: code {done.returncode}, {time.monotonic() - started:.1f} s, {files}")
            print((done.stdout + done.stderr)[-3000:])
            passed = passed and done.returncode == 0 and "page.raw" in files
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
