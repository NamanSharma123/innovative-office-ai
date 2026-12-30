"""No external traffic, including in the negative tests."""
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path

from core.local_network import _guard


class LocalNetwork(unittest.TestCase):
    def test_policy(self):
        with socket.socket() as sock:
            for event in ("socket.bind", "socket.connect", "socket.sendto", "socket.sendmsg"):
                _guard(event, (sock, ("127.0.0.1", 3210)))
                for host in ("0.0.0.0", "::", "192.0.2.1", "2001:db8::1", "example.invalid", "127.0.0.1.example"):  # noqa: S104
                    with self.assertRaises(PermissionError):
                        _guard(event, (sock, (host, 3210)))
        for event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"):
            with self.assertRaises(PermissionError):
                _guard(event, ("example.invalid",))

    def test_hook_in_separate_interpreter(self):
        # Audit hooks are process-wide. Never leave one in the test runner.
        script = """
import socket
import sys
from core.local_network import install
install()
install()
with socket.socket() as probe:
    for event, args in (
        ('socket.getaddrinfo', ('synthetic.invalid', 443, 0, 0, 0)),
        ('socket.connect', (probe, ('192.0.2.1', 443))),
        ('socket.sendto', (probe, ('192.0.2.1', 53))),
    ):
        try:
            sys.audit(event, *args)
        except PermissionError as exc:
            if 'offline policy' not in str(exc):
                raise
        else:
            raise RuntimeError('blocked audit event was accepted')
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    with socket.create_connection(listener.getsockname(), timeout=2):
        listener.accept()[0].close()
with socket.socket() as sock:
    try:
        sock.bind(('0.0.0.0', 0))
    except PermissionError as exc:
        if 'offline policy' not in str(exc):
            raise
    else:
        raise RuntimeError('wildcard bind allowed')
"""
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "apps/backend"))
        subprocess.run(  # noqa: S603 - current interpreter with a fixed test script
            [sys.executable, "-c", script], env=env, timeout=15, check=True,
        )
