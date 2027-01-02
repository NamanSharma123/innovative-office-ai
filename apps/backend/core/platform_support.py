"""What this operating system can do today, stated honestly (cross-platform architecture, ADR 0010 draft).

Shared business logic never tests `sys.platform` to decide a security question. It asks this module, which maps each
operating-system capability to the adapter that implements it, or says that none exists yet. A capability that is not
"available" is refused with its fixed reason: nothing falls back to a weaker mechanism and no platform is called
supported because Python runs there.

States: "available" (an adapter exists and is used), "not_implemented" (planned, nothing exists), "blocked" (an
architecture decision or an operating-system limit prevents the planned approach: see `reason`). "available" says
the code exists on that platform; whether it was tested there is recorded only in docs/platform/PLATFORM-VERIFICATION-MATRIX.md.
"""

import platform
import sys
from dataclasses import dataclass

WINDOWS, MACOS_ARM64, MACOS_X64, LINUX, UNSUPPORTED = "windows", "macos-arm64", "macos-x64", "linux", "unsupported"
KNOWN = (WINDOWS, MACOS_ARM64, MACOS_X64, LINUX)

CAPABILITIES = (
    "desktop_shell",        # native window hosting the React UI (pywebview)
    "credential_delivery",  # how the launch credential reaches the page's own API calls, never JavaScript
    "editor_host",          # the real LibreOffice editor inside the application window
    "editor_isolation",     # restricted editor process: working folder only
    "network_isolation",    # the editor and its children cannot use the network
    "parser_sandbox",       # PDF, picture and recognition parsing of untrusted files in a restricted process
    "private_storage",      # per-user private data folder and access checks
    "secret_protection",    # at-rest protection of the conversation store and keys
    "engine_detection",     # finding the product's own LibreOffice
    "native_packaging",     # installer format for this platform
)


@dataclass(frozen=True)
class Capability:
    state: str
    reason: str = ""


def current() -> str:
    if sys.platform == "win32":
        return WINDOWS
    if sys.platform == "darwin":
        return MACOS_ARM64 if platform.machine().lower() in ("arm64", "aarch64") else MACOS_X64
    if sys.platform.startswith("linux"):
        return LINUX
    return UNSUPPORTED


_AVAILABLE = Capability("available")
_PLANNED = Capability("not_implemented", "No adapter exists for this platform yet.")

_WINDOWS: dict[str, Capability] = {name: _AVAILABLE for name in CAPABILITIES}
_WINDOWS["native_packaging"] = Capability("available", "Unsigned internal alpha (zip and PowerShell setup); no MSI.")

_EDITOR_HOST_BLOCKED = Capability(
    "blocked",
    "An application cannot embed another process's native window here. Needs an owner decision (ADR 0010: "
    "LibreOfficeKit adapter) before any code is written.",
)
_POSIX_COMMON: dict[str, Capability] = {
    "desktop_shell": Capability(
        "not_implemented", "The pywebview shell for the platform web view is not written; only --check runs."
    ),
    "credential_delivery": Capability(
        "not_implemented", "Server side (bootstrap cookie, ADR 0010 D1) exists; the shell that uses it is not written."
    ),
    "editor_host": _EDITOR_HOST_BLOCKED,
    "editor_isolation": _PLANNED,
    "network_isolation": Capability(
        "not_implemented", "Windows Firewall rules do not apply: a native mechanism is needed (sandbox, namespaces)."
    ),
    "parser_sandbox": Capability(
        "not_implemented", "AppContainer is Windows only: untrusted files are refused here (fail closed)."
    ),
    "private_storage": Capability("available", "POSIX owner and 0700 checks exist; not tested on this platform."),
    "secret_protection": Capability("not_implemented", "Windows DPAPI only; Keychain or Secret Service needed."),
    "engine_detection": Capability("not_implemented", "Detection reads the Windows registry only."),
    "native_packaging": _PLANNED,
}
# macOS (collaborator branch feature/macos-native): a Cocoa/WebKit shell, a native scheme handler that adds the launch
# credential in Python only, and sandbox-exec workers for PDF and OCR. Written and exercised by the macOS collaborator
# on one Apple Silicon Mac; not re-run here. Editing is a LibreOfficeKit prototype, not a product feature.
_MACOS: dict[str, Capability] = {
    **_POSIX_COMMON,
    "desktop_shell": Capability("available", "Cocoa/WebKit window (ADR 0011). Exercised on one Mac only."),
    "credential_delivery": Capability(
        "available", "Native scheme relay adds the credential in Python; none reaches JavaScript, URLs or cookies."
    ),
    "editor_host": Capability(
        "blocked", "LibreOfficeKit (ADR 0010 D2); draft editing only, no complete interactive host."
    ),
    "parser_sandbox": Capability(
        "available", "sandbox-exec worker for PDF and OCR; synthetic tests, one Mac, no independent review."
    ),
    "native_packaging": Capability("available", "Ad-hoc signed development .app only; not sandboxed or notarized."),
}
_LINUX_EDITOR = Capability(
    "blocked",
    "X11 could reparent a window, Wayland cannot; one approach for all platforms is needed (ADR 0010).",
)
_TABLE: dict[str, dict[str, Capability]] = {
    WINDOWS: _WINDOWS,
    MACOS_ARM64: _MACOS,
    MACOS_X64: _POSIX_COMMON,
    LINUX: {
        **_POSIX_COMMON, "editor_host": _LINUX_EDITOR,
        "parser_sandbox": Capability(
            "available", "Landlock and seccomp worker for PDF, x86-64 and Linux 6.2 or later; no independent review."
        ),
    },
    UNSUPPORTED: {name: Capability("not_implemented", "Unsupported operating system.") for name in CAPABILITIES},
}


def capabilities(name: str | None = None) -> dict[str, Capability]:
    return dict(_TABLE[current() if name is None else name])


def can_open_window(name: str | None = None) -> bool:
    return capabilities(name)["desktop_shell"].state == "available"


def refusal_text(name: str | None = None) -> str:
    """The sentence shown when the application window cannot start here. Fixed text, no paths."""
    shown = current() if name is None else name
    capability = capabilities(shown)["desktop_shell"]
    return (
        f"Innovative Office AI does not have a desktop window for this platform ({shown}) yet: {capability.reason} "
        "The background service check still works with --check."
    )


def report(name: str | None = None) -> dict[str, dict[str, str]]:
    return {key: {"state": value.state, "reason": value.reason} for key, value in capabilities(name).items()}
