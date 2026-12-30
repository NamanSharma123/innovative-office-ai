"""Defence against unintended network use by Python libraries in the desktop runtime.

The GUI and engine IPC use numeric loopback. Keep the parser's loopback isolation
probe dependent on OS enforcement. Native code still needs its own OS boundary.
"""
import socket
import sys
from typing import Any

_INSTALLED = False
_LOCAL = ("127.0.0.1", "::1", b"127.0.0.1", b"::1")
_ENDPOINTS = frozenset(("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"))
_RESOLVERS = frozenset(("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"))


def _guard(event: str, args: tuple[Any, ...]) -> None:
    if event in _ENDPOINTS:
        sock, address = args[:2]
        if sock.family == getattr(socket, "AF_UNIX", None):
            return
        if (sock.family in (socket.AF_INET, socket.AF_INET6)
                and isinstance(address, tuple) and address and address[0] in _LOCAL):
            return
    elif event in _RESOLVERS:
        # Waitress parses its numeric default before using our already-bound socket.
        # This permits parsing only. Binding or connecting to a wildcard remains forbidden.
        if event == "socket.getaddrinfo" and args[0] == "0.0.0.0":  # noqa: S104 - parsing only
            return
        # Waitress requests numeric host and service for the pre-bound loopback listener.
        if event == "socket.getnameinfo" and isinstance(args[0], tuple) and args[0] and args[0][0] in _LOCAL:
            return
        if event in ("socket.getaddrinfo", "socket.gethostbyname") and args[0] in _LOCAL:
            return
    else:
        return
    raise PermissionError("Desktop offline policy refused a network operation")


def install() -> None:
    global _INSTALLED
    if not _INSTALLED:
        sys.addaudithook(_guard)
        _INSTALLED = True
