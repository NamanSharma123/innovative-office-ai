"""The worker's start. The container itself is tested in tests/security."""

import json
import subprocess
import sys

from jobs.process_runner import BACKEND_ROOT

START = '''
import os, sys
sys.path.insert(0, sys.argv[1])
real = os.open
def closed(path, *arguments, **options):
    if path == os.devnull:
        raise PermissionError(13, "Permission denied")
    return real(path, *arguments, **options)
os.open = closed
from jobs.worker_main import main
sys.exit(main())
'''


def test_a_worker_starts_where_the_null_device_may_not_be_opened() -> None:
    """Seen in the parser container on Windows Server: output of a library must still not reach the protocol."""
    request = {"target": "builtins:print", "params": "library noise", "workdir": "."}
    done = subprocess.run(  # noqa: S603 - this interpreter, fixed program
        [sys.executable, "-c", START, str(BACKEND_ROOT)], input=json.dumps(request).encode() + b"\n",
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, check=False,
    )
    assert done.returncode == 0
    assert [json.loads(line) for line in done.stdout.splitlines()] == [{"result": None}]
