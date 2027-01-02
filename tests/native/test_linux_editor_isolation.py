"""The real office engine on Linux: inside its walls while a document is open, and useless without them."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.native import office_engine

# The editor's library started in the same way as the application does, but with nothing closed in.
OPEN = """import ctypes, json, os, sys
given = [item.encode() for item in json.loads(sys.argv[1])]
sys.exit(ctypes.CDLL(given[0].decode()).main(len(given), (ctypes.c_char_p * (len(given) + 1))(*given, None)))"""


@unittest.skipUnless(sys.platform == "linux" and office_engine.AVAILABLE, office_engine.NEEDED)
class LinuxEditorIsolation(unittest.TestCase):
    def setUp(self):
        from engine import mac_documents

        self.helper, self.engine = office_engine.paths()
        self.enterContext(patch.object(mac_documents, "paths", return_value=(self.helper, self.engine)))

    def test_an_open_editor_is_closed_in(self):
        from engine import mac_live

        session = mac_live.Session("writer", "words", 0, "plain")
        self.addCleanup(session.close)
        self.assertEqual(session.send("view")["result"], "ok")

        def state(pid: int) -> dict[str, str]:
            lines = Path(f"/proc/{pid}/status").read_text().splitlines()
            return {name: value.strip() for name, _, value in (line.partition(":") for line in lines)}

        own, editor = state(os.getpid()), state(session.proc.pid)
        self.assertEqual(own["Seccomp"], "0")  # control: this test is not closed in
        self.assertEqual((editor["Seccomp"], editor["NoNewPrivs"]), ("2", "1"))
        opened = [str(entry.readlink()) for entry in Path(f"/proc/{session.proc.pid}/fd").iterdir()]
        self.assertTrue(opened)
        self.assertEqual([name for name in opened if name.startswith("socket:")], [])

    def test_the_editor_refuses_to_work_without_its_walls(self):
        """Its own probe reads a file outside, asks for the network and starts a process. If any works, it stops."""
        with tempfile.TemporaryDirectory() as name, socket.create_server(("127.0.0.1", 0)) as server:
            job = Path(name).resolve() / "job"
            job.mkdir()
            (job.parent / "canary").write_text("private")
            given = [str(self.helper), str(self.engine), job.as_uri(), str(server.getsockname()[1]), "0", "0", "live"]
            done = subprocess.run(  # noqa: S603 - this interpreter and the engine under test
                [sys.executable, "-c", OPEN, json.dumps(given)], cwd=job, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=30, check=False)
            self.assertEqual(done.returncode, 2, done.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
