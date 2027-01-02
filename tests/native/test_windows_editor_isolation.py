"""The real office engine on Windows: inside its container while a document is open, and useless without it."""

import ctypes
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
OPEN = """import ctypes, json, sys
given = [item.encode() for item in json.loads(sys.argv[1])]
sys.exit(ctypes.CDLL(given[0].decode()).ioai_office(len(given), (ctypes.c_char_p * (len(given) + 1))(*given, None)))"""
QUERY_LIMITED, TOKEN_QUERY, CAPABILITIES, IS_APPCONTAINER = 0x1000, 8, 30, 29


def container(pid: int) -> tuple[bool, int]:
    """Whether Windows runs this process in an AppContainer, and how many rights the container was given."""
    kernel, security = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    security.OpenProcessToken.argtypes = (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p)
    security.GetTokenInformation.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong,
                                             ctypes.c_void_p)
    process, token = kernel.OpenProcess(QUERY_LIMITED, False, pid), ctypes.c_void_p()
    if not process:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not security.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        found = []
        for kind in (IS_APPCONTAINER, CAPABILITIES):
            room, used = ctypes.create_string_buffer(4096), ctypes.c_ulong()
            if not security.GetTokenInformation(token, kind, room, len(room), ctypes.byref(used)):
                raise ctypes.WinError(ctypes.get_last_error())
            found.append(int.from_bytes(room.raw[:4], "little"))
        return bool(found[0]), found[1]
    finally:
        if token:
            kernel.CloseHandle(token)
        kernel.CloseHandle(process)


@unittest.skipUnless(sys.platform == "win32" and office_engine.AVAILABLE, office_engine.NEEDED)
class WindowsEditorIsolation(unittest.TestCase):
    def setUp(self):
        from engine import mac_documents

        self.helper, self.engine = office_engine.paths()
        self.enterContext(patch.object(mac_documents, "paths", return_value=(self.helper, self.engine)))

    def test_an_open_editor_is_closed_in(self):
        import psutil

        from engine import mac_live

        session = mac_live.Session("writer", "words", 0, "plain")
        self.addCleanup(session.close)
        self.assertEqual(session.send("view")["result"], "ok")
        editor = session.proc._process.pid
        self.assertFalse(container(os.getpid())[0])  # control: this test is not closed in
        closed_in, rights = container(editor)
        self.assertTrue(closed_in)
        # One right at most: to read the program's own files. None of Windows' rights to a network.
        self.assertLessEqual(rights, 1)
        running = psutil.Process(editor)
        self.assertEqual(running.net_connections(), [])
        self.assertEqual(running.children(), [])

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
            self.assertEqual(done.returncode, 41, done.stderr[-500:])  # 40, and the first wall it found open


if __name__ == "__main__":
    unittest.main()
