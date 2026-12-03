"""Application-owned folders readable only by the current user (SR-21, review F9).

Windows ignores POSIX modes, so a protected DACL (no inherited entries) granting only the current user and
SYSTEM is applied and read back. This does not protect against administrators or same-user processes.
"""

import os
import re
import stat
import sys
from pathlib import Path

_SYSTEM_SID = "S-1-5-18"
_ADMINISTRATORS_SID = "S-1-5-32-544"
MAX_CHECKED_ENTRIES = 5000
_INSTALLER_SID = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"  # TrustedInstaller owns C:\
_RIGHTS = {
    "GA": 0x10000000, "GR": 0x80000000, "GW": 0x40000000, "GX": 0x20000000, "RC": 0x20000, "SD": 0x10000,
    "WD": 0x40000, "WO": 0x80000, "CC": 0x1, "DC": 0x2, "LC": 0x4, "SW": 0x8, "RP": 0x10, "WP": 0x20, "DT": 0x40,
    "LO": 0x80, "CR": 0x100, "FA": 0x1F01FF, "FR": 0x120089, "FW": 0x120116, "FX": 0x1200A0,
}
# Delete (rename), delete a child, change the access list, take ownership, everything.
_RISKY_RIGHTS = 0x10000 | 0x40 | 0x40000 | 0x80000 | 0x10000000


class PrivateDirectoryError(OSError):
    """Carries only a fixed code."""


def ensure_private_directory(path: Path, check_contents: bool = False) -> Path:
    """Creates the folder if needed, restricts it and verifies the result. Fails closed.

    `check_contents` also verifies everything already inside: a planted file with its own protected access
    list keeps that list when the folder is restricted (review H1).
    """
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise PrivateDirectoryError("not_a_plain_directory")
    if sys.platform == "win32":
        _restrict_windows(path)
    else:
        path.chmod(0o700)
    verify_private_directory(path)
    if check_contents:
        verify_contents(path)
    return path


def verify_contents(root: Path) -> None:
    """Every existing entry must have a trusted owner and grant access to nobody else. Links are refused."""
    checked = 0
    pending = [root]
    while pending:
        for entry in pending.pop().iterdir():
            checked += 1
            if checked > MAX_CHECKED_ENTRIES:
                raise PrivateDirectoryError("too_many_entries")
            if entry.is_symlink() or entry.is_junction():
                raise PrivateDirectoryError("link_inside")
            _verify_access(entry, require_protected=False)
            if entry.is_dir():
                pending.append(entry)


def verify_private_directory(path: Path) -> None:
    _verify_access(path, require_protected=True)


def verify_ancestors(path: Path) -> None:
    """No other account may rename, delete or re-permission any folder above `path` (review M2).

    A private folder is not enough: whoever controls a folder above it can swap the whole subtree. Creating
    siblings is allowed, which is why a drive root that lets users add folders still passes.
    """
    for folder in path.absolute().parents:
        if sys.platform == "win32":
            user = _current_user_sid()
            trusted = {user, _canonical_sid(user), _SYSTEM_SID, "SY", _ADMINISTRATORS_SID, "BA", _INSTALLER_SID}
            owner, _, entries = _parse_security(_read_security(folder))
            if owner not in trusted:
                raise PrivateDirectoryError("ancestor_owner_untrusted")
            # Owner Rights only applies to the owner, who was just checked.
            trusted |= {"OW", "S-1-3-4"}
            # A drive root cannot itself be renamed or deleted.
            risky = _RISKY_RIGHTS & ~_RIGHTS["SD"] if folder == folder.parent else _RISKY_RIGHTS
            for entry in entries:
                if len(entry) != 6 or entry[0] not in ("A", "D"):
                    raise PrivateDirectoryError("ancestor_access_unreadable")
                kind, flags, rights, _, _, account = entry
                # Inherit-only entries do not apply to this folder itself.
                if kind == "A" and "IO" not in flags and account not in trusted and _access_mask(rights) & risky:
                    raise PrivateDirectoryError("ancestor_access_too_broad")
        else:
            info = folder.stat()
            if info.st_uid not in (0, os.getuid()):
                raise PrivateDirectoryError("ancestor_owner_untrusted")
            if info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
                raise PrivateDirectoryError("ancestor_access_too_broad")


def _access_mask(rights: str) -> int:
    """The rights field of an SDDL entry: hexadecimal, or two-letter codes. Unknown codes fail closed."""
    if rights.startswith("0x"):
        return int(rights, 16)
    codes = [rights[i : i + 2] for i in range(0, len(rights), 2)]
    if any(code not in _RIGHTS for code in codes):
        raise PrivateDirectoryError("ancestor_access_unreadable")
    mask = 0
    for code in codes:
        mask |= _RIGHTS[code]
    return mask


def _verify_access(path: Path, require_protected: bool) -> None:
    if sys.platform == "win32":
        user = _current_user_sid()
        owner, flags, entries = _parse_security(_read_security(path))
        # Windows writes some accounts as two-letter aliases, so compare with its own spelling (review H10).
        allowed = {user, _SYSTEM_SID, "SY", _canonical_sid(user)}
        # Elevated processes create objects owned by Administrators; administrators are out of scope.
        if owner not in allowed | {_ADMINISTRATORS_SID, "BA"}:
            raise PrivateDirectoryError("unexpected_owner")
        if require_protected and "P" not in flags:
            raise PrivateDirectoryError("access_list_inherited")
        if any(len(entry) != 6 or entry[0] != "A" or entry[5] not in allowed for entry in entries):
            raise PrivateDirectoryError("access_list_too_broad")
    else:
        info = path.lstat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise PrivateDirectoryError("access_too_broad")


def _parse_security(sddl: str) -> tuple[str, str, list[list[str]]]:
    """(owner, DACL flags, entries) of an `O:...D:...` string. Anything unexpected fails closed."""
    match = re.fullmatch(r"O:([A-Z]{2}|S-[0-9-]+)D:([A-Z]*)((?:\([^()]*\))+)", sddl)
    if match is None:
        raise PrivateDirectoryError("access_list_unreadable")
    return match.group(1), match.group(2), [item.split(";") for item in re.findall(r"\(([^()]*)\)", match.group(3))]


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _OWNER = 0x00000001
    _DACL = 0x00000004
    _PROTECTED_DACL = 0x80000000
    _SE_FILE_OBJECT = 1

    def _advapi() -> ctypes.WinDLL:
        return ctypes.WinDLL("advapi32", use_last_error=True)

    def _free(pointer: object) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree(pointer)

    def _current_user_sid() -> str:
        advapi = _advapi()
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            raise PrivateDirectoryError("token_unavailable")
        try:
            advapi.GetTokenInformation.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
            ]
            needed = wintypes.DWORD()
            advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
            buffer = ctypes.create_string_buffer(needed.value)
            if not advapi.GetTokenInformation(token, 1, buffer, needed, ctypes.byref(needed)):
                raise PrivateDirectoryError("token_unavailable")
            # TOKEN_USER starts with the SID pointer.
            sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
            advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            text = ctypes.c_void_p()
            if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                raise PrivateDirectoryError("token_unavailable")
            try:
                return ctypes.wstring_at(text)
            finally:
                _free(text)
        finally:
            kernel32.CloseHandle(token)

    def _restrict_windows(path: Path) -> None:
        advapi = _advapi()
        sddl = f"D:P(A;OICI;FA;;;{_current_user_sid()})(A;OICI;FA;;;SY)"
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
        ]
        descriptor = ctypes.c_void_p()
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
            raise PrivateDirectoryError("access_list_invalid")
        try:
            advapi.GetSecurityDescriptorDacl.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(wintypes.BOOL),
            ]
            present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
            if not advapi.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            ):
                raise PrivateDirectoryError("access_list_invalid")
            advapi.SetNamedSecurityInfoW.argtypes = [
                wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p,
            ]
            advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
            # Propagates to existing children as well as new ones.
            if advapi.SetNamedSecurityInfoW(
                str(path), _SE_FILE_OBJECT, _DACL | _PROTECTED_DACL, None, None, dacl, None
            ):
                raise PrivateDirectoryError("access_list_not_applied")
        finally:
            _free(descriptor)

    def _canonical_sid(sid: str) -> str:
        """The spelling Windows itself uses for this SID in SDDL text."""
        advapi = _advapi()
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
        ]
        descriptor = ctypes.c_void_p()
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f"O:{sid}", 1, ctypes.byref(descriptor), None
        ):
            raise PrivateDirectoryError("access_list_invalid")
        try:
            advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
            ]
            text = ctypes.c_void_p()
            if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, 1, _OWNER, ctypes.byref(text), None
            ):
                raise PrivateDirectoryError("access_list_unreadable")
            try:
                return ctypes.wstring_at(text).removeprefix("O:")
            finally:
                _free(text)
        finally:
            _free(descriptor)

    def _read_security(path: Path) -> str:
        advapi = _advapi()
        advapi.GetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ]
        advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
        descriptor = ctypes.c_void_p()
        if advapi.GetNamedSecurityInfoW(
            str(path), _SE_FILE_OBJECT, _OWNER | _DACL, None, None, None, None, ctypes.byref(descriptor)
        ):
            raise PrivateDirectoryError("access_list_unreadable")
        try:
            advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
            ]
            text = ctypes.c_void_p()
            if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, 1, _OWNER | _DACL, ctypes.byref(text), None
            ):
                raise PrivateDirectoryError("access_list_unreadable")
            try:
                return ctypes.wstring_at(text)
            finally:
                _free(text)
        finally:
            _free(descriptor)
