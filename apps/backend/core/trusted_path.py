"""Is a program folder safe from changes by ordinary users? (review J5, Windows)

Code from this folder runs as whoever uses the application, so only administrators, the system and
TrustedInstaller may own it or change it. Any doubt means "not trusted".
"""

import sys
from collections.abc import Iterable
from pathlib import Path

TRUSTED_SIDS = frozenset(
    {
        "S-1-5-18",  # SYSTEM
        "S-1-5-32-544",  # Administrators
        "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",  # TrustedInstaller
    }
)
_CREATOR_OWNER = "S-1-3-0"
_DELETE, _WRITE_DAC, _WRITE_OWNER = 0x00010000, 0x00040000, 0x00080000
_GENERIC_ALL, _GENERIC_WRITE = 0x10000000, 0x40000000
_WRITE_DATA, _APPEND_DATA, _DELETE_CHILD = 0x2, 0x4, 0x40
# Rights that let someone change the program files themselves.
CHANGE_CONTENT = (
    _WRITE_DATA | _APPEND_DATA | _DELETE_CHILD | _DELETE | _WRITE_DAC | _WRITE_OWNER | _GENERIC_ALL | _GENERIC_WRITE
)
# On a parent folder, only rights that let someone replace the child. Creating other entries is harmless
# (a drive root normally lets users create folders).
REPLACE_CHILD = _DELETE_CHILD | _WRITE_DAC | _WRITE_OWNER | _GENERIC_ALL
_ALLOW, _INHERIT_ONLY = 0, 0x08
_DENY = 1


def entries_allow_change(owner: str, entries: Iterable[tuple[int, int, int, str]], rights: int) -> bool:
    """`entries` are (type, flags, access mask, SID). True if an untrusted account could use `rights`."""
    if owner not in TRUSTED_SIDS:
        return True
    for kind, flags, mask, sid in entries:
        if kind == _DENY or flags & _INHERIT_ONLY or sid in TRUSTED_SIDS or sid == _CREATOR_OWNER:
            continue
        # Entry kinds this code does not understand count as granting.
        if kind != _ALLOW or mask & rights:
            return True
    return False


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _AclSize(ctypes.Structure):
        _fields_ = [("AceCount", wintypes.DWORD), ("InUse", wintypes.DWORD), ("Free", wintypes.DWORD)]

    class _AceHeader(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.WORD)]

    def read_security(path: Path) -> tuple[str, list[tuple[int, int, int, str]]]:
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        pointer = ctypes.POINTER(ctypes.c_void_p)
        advapi.GetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, pointer, ctypes.c_void_p, pointer, ctypes.c_void_p, pointer
        ]
        advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
        advapi.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
        advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, pointer]
        advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, pointer]

        def sid_text(address: int) -> str:
            text = ctypes.c_void_p()
            if not advapi.ConvertSidToStringSidW(address, ctypes.byref(text)):
                raise OSError("unreadable_security")
            try:
                return ctypes.wstring_at(text)
            finally:
                kernel32.LocalFree(text)

        owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        if advapi.GetNamedSecurityInfoW(
            str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
        ):
            raise OSError("unreadable_security")
        try:
            # A missing access list grants everyone everything.
            if not dacl.value or owner.value is None:
                raise OSError("unreadable_security")
            size = _AclSize()
            if not advapi.GetAclInformation(dacl, ctypes.byref(size), ctypes.sizeof(size), 2):
                raise OSError("unreadable_security")
            entries = []
            for index in range(size.AceCount):
                ace = ctypes.c_void_p()
                if not advapi.GetAce(dacl, index, ctypes.byref(ace)) or ace.value is None:
                    raise OSError("unreadable_security")
                header = _AceHeader.from_address(ace.value)
                if header.AceType in (_ALLOW, _DENY):
                    mask = wintypes.DWORD.from_address(ace.value + 4).value
                    entries.append((int(header.AceType), int(header.AceFlags), int(mask), sid_text(ace.value + 8)))
                else:
                    entries.append((int(header.AceType), int(header.AceFlags), 0, ""))
            return sid_text(owner.value), entries
        finally:
            kernel32.LocalFree(descriptor)


def is_protected_program(directory: Path, files: Iterable[str]) -> bool:
    """The folder, the named files and every parent folder resist change by ordinary users."""
    if sys.platform != "win32":
        return False
    try:
        checks = [(directory, CHANGE_CONTENT), *((directory / name, CHANGE_CONTENT) for name in files)]
        checks += [(parent, REPLACE_CHILD) for parent in directory.parents]
        for target, rights in checks:
            if target.is_symlink() or target.is_junction() or entries_allow_change(*read_security(target), rights):
                return False
    except OSError:
        return False
    return True
