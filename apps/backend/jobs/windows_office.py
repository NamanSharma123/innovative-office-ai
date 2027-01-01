"""The office engine on Windows, for one document: inside an AppContainer of its own, then loaded into this process.

The container has no network, may not start another program, and can write only to this document's folder. The editor's
library checks those walls itself before it opens a document. Its protocol on standard input and output is that of
macos_live.hpp.
"""

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

VARIABLE = "IOAI_OFFICE"
MEMORY = 2 * 1024 * 1024 * 1024
START_SECONDS = 60


class Engine:
    """The parts of `subprocess.Popen` that an open document uses.

    The container's name is held by one thread for as long as the document is open: Windows ties it to the thread.
    """

    def __init__(self, arguments: list[str], job: Path, *, restrict_ui: bool = True) -> None:
        self._process: Any = None
        self._group: Any = None
        self._error: BaseException | None = None
        self._ready, self._end, self._closing = threading.Event(), threading.Event(), threading.Lock()
        self._keeper = threading.Thread(target=self._keep, args=(arguments, job, restrict_ui), daemon=True)
        self._keeper.start()
        if not self._ready.wait(START_SECONDS) or self._error is not None:
            self._end.set()
            raise OSError("the office engine could not be closed in") from self._error
        process: Any = self._process
        self.stdin, self.stdout = process.stdin, process.stdout

    def _keep(self, arguments: list[str], job: Path, restrict_ui: bool) -> None:
        from ioai_launcher.process_group import ProcessGroup
        from jobs import appcontainer, parser_boundary

        try:
            with appcontainer.container() as identity:
                appcontainer.grant(job, identity.sid_text, "(M)")
                try:
                    environment = parser_boundary.worker_environment(job)
                    environment[VARIABLE] = json.dumps(arguments)
                    self._group = ProcessGroup(memory_limit_bytes=MEMORY, process_limit=1, restrict_ui=restrict_ui)
                    self._process = appcontainer.spawn(
                        identity, self._group, parser_boundary.worker_command("jobs.windows_office"), environment, job,
                        no_children=True)
                    self._ready.set()
                    self._end.wait()
                finally:
                    self.kill()
                    # The name is used again by later documents, so a folder that survives must not stay open to it.
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        appcontainer.revoke(job, identity.sid_text)
        except BaseException as error:
            self._error = error
            self._ready.set()

    def poll(self) -> int | None:
        code: int | None = self._process.poll()
        return code

    def wait(self, timeout: float | None = None) -> int:
        """Also lets go of the container once the engine has ended."""
        end = None if timeout is None else time.monotonic() + timeout
        while (code := self.poll()) is None:
            if end is not None and time.monotonic() > end:
                raise subprocess.TimeoutExpired("office engine", timeout or 0)
            time.sleep(0.01)
        self._end.set()
        self._keeper.join(timeout=30)
        self._process.close()
        return code

    def kill(self) -> None:
        with self._closing:  # A watchdog and the thread that keeps the container may both end it.
            if self._group is not None:
                self._group.close()


def main() -> int:
    import ctypes

    try:
        helper, engine, job, *arguments = json.loads(os.environ.pop(VARIABLE))
    except (ValueError, KeyError):
        return 3
    given = [b"ioai-office", engine.encode(), Path(job).as_uri().encode(), *(item.encode() for item in arguments)]
    try:
        library = ctypes.CDLL(helper)
    except OSError:
        return 30
    return int(library.ioai_office(len(given), (ctypes.c_char_p * (len(given) + 1))(*given, None)))


if __name__ == "__main__":
    sys.exit(main())
