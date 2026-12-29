"""Windows data protection (DPAPI): encrypts so that only this Windows account on this computer can read it.

It protects against other accounts and against a copied or stolen disk. It does not protect against programs running as
the same user. There is no fallback: where it is unavailable, nothing is stored.
"""

import ctypes
import sys
from ctypes import wintypes

_NO_PROMPT = 0x1
_PURPOSE = b"innovative-office-ai:assistant-history:v1"


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _call(name: str, data: bytes, purpose_text: bytes = _PURPOSE) -> bytes:
    if sys.platform != "win32":
        raise OSError("data protection is only available on Windows")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    source, source_buffer = _blob(data)
    purpose, purpose_buffer = _blob(purpose_text)
    target = _Blob()
    done = getattr(crypt32, name)(
        ctypes.byref(source), None, ctypes.byref(purpose), None, None, _NO_PROMPT, ctypes.byref(target)
    )
    del source_buffer, purpose_buffer
    if not done:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel32.LocalFree(target.data)


def protect(data: bytes, purpose: bytes = _PURPOSE) -> bytes:
    """`purpose` is mixed into the protection: data protected for one purpose cannot be opened for another."""
    return _call("CryptProtectData", data, purpose)


def unprotect(data: bytes, purpose: bytes = _PURPOSE) -> bytes:
    return _call("CryptUnprotectData", data, purpose)
