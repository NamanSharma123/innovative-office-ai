"""The decisions of the Windows setup program, without Windows: the script it starts and the registry are stand-ins."""

import argparse
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "packaging"))

import windows_kit  # noqa: E402
import windows_setup as ws  # noqa: E402

NAMES = ("Install.ps1", "Uninstall.ps1", "VERSION.txt", "app/InnovativeOfficeAI.exe")


class Person(ws.Screen):
    def __init__(self, agrees: bool = True, desktop: bool = False) -> None:
        super().__init__(quiet=False)
        self.agrees, self.desktop, self.seen = agrees, desktop, []  # type: ignore[var-annotated]

    def _box(self, text: str, kind: int) -> int:
        self.seen.append(text)
        if kind & 0x4:
            return 6 if self.desktop else 7
        return 1 if self.agrees else 2


@pytest.fixture
def kit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "windows"))
    monkeypatch.setattr(ws, "SPARE_BYTES", 0)
    package = tmp_path / "kit" / "package"
    (package / "app").mkdir(parents=True)
    for name in NAMES:
        (package / name).write_text("0.1.0-dev7\n" if name == "VERSION.txt" else name)
    (package / "SHA256SUMS.txt").write_text("".join(f"{ws.sha256(package / name)}  {name}\n" for name in NAMES))
    return tmp_path / "kit"


def pins(kit: Path, runtime: str | None = None) -> dict[str, str | None]:
    return {"package": ws.sha256(kit / "package" / "SHA256SUMS.txt"), "webview2": runtime}


def options(**given: Any) -> argparse.Namespace:
    return argparse.Namespace(**{"target": None, "desktop_shortcut": False, "log": None, **given})


def target(kit: Path) -> Path:
    return kit.parent / "local" / "Programs" / ws.FOLDER


def put_installed(folder: Path, version: str) -> None:
    folder.mkdir(parents=True)
    (folder / ws.MARKER).write_bytes(b"\xef\xbb\xbf" + ws.MARKER_TEXT.encode() + b"\r\n")
    (folder / "VERSION.txt").write_text(version)


class Runs:
    def __init__(self, code: int = 0) -> None:
        self.commands: list[list[str]] = []
        self.code = code

    def __call__(self, command: list[str], **_: Any) -> SimpleNamespace:
        self.commands.append(command)
        return SimpleNamespace(returncode=self.code)


def test_a_new_installation_runs_the_checked_script_for_this_user(kit: Path) -> None:
    run, person = Runs(), Person(desktop=True)
    assert ws.setup(kit, pins(kit), options(), person, run=run, runtime=lambda: "140.0") == 0
    (command,) = run.commands
    assert command[command.index("-File") + 1] == str(kit / "package" / "Install.ps1")
    assert command[command.index("-Target") + 1] == str(target(kit))
    assert "-Register" in command and "-DesktopShortcut" in command and "-Upgrade" not in command


def test_nothing_runs_when_the_person_cancels(kit: Path) -> None:
    run = Runs()
    assert ws.setup(kit, pins(kit), options(), Person(agrees=False), run=run, runtime=lambda: "140.0") == 2
    assert not run.commands


@pytest.mark.parametrize("name", ["Install.ps1", "Uninstall.ps1", "VERSION.txt", "SHA256SUMS.txt"])
def test_a_changed_setup_file_is_refused_before_anything_runs(kit: Path, name: str) -> None:
    given, run = pins(kit), Runs()
    with (kit / "package" / name).open("a") as file:
        file.write(" ")
    with pytest.raises(ws.Refused):
        ws.setup(kit, given, options(), Person(), run=run, runtime=lambda: "140.0")
    assert not run.commands


@pytest.mark.parametrize(("old", "word"), [("0.1.0-dev7", "Repair"), ("0.1.0-dev6", "upgraded")])
def test_an_installed_copy_is_repaired_or_upgraded(kit: Path, old: str, word: str) -> None:
    put_installed(target(kit), old)
    run, person = Runs(), Person()
    assert ws.setup(kit, pins(kit), options(), person, run=run, runtime=lambda: "140.0") == 0
    assert "-Upgrade" in run.commands[0] and word in person.seen[0]


def test_a_newer_copy_is_not_replaced(kit: Path) -> None:
    put_installed(target(kit), "0.1.0-dev7.1")
    with pytest.raises(ws.Refused, match="newer"):
        ws.setup(kit, pins(kit), options(), Person(), run=Runs(), runtime=lambda: "140.0")


def test_versions_are_compared_as_numbers() -> None:
    assert ws.plan("0.1.0-dev9", "0.1.0-dev10") == "upgrade"


def test_a_failed_script_is_reported_as_failed(kit: Path) -> None:
    with pytest.raises(ws.Refused, match="not installed"):
        ws.setup(kit, pins(kit), options(), Person(), run=Runs(1), runtime=lambda: "140.0")


def test_too_little_space_and_too_long_a_folder_are_refused(kit: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    far = Path(Path.cwd().anchor + "x" * 240)
    with pytest.raises(ws.Refused, match="too long"):
        ws.setup(kit, pins(kit), options(target=far), Person(), run=Runs(), runtime=lambda: "1")
    monkeypatch.setattr(ws, "SPARE_BYTES", 2 ** 60)
    with pytest.raises(ws.Refused, match="space"):
        ws.setup(kit, pins(kit), options(), Person(), run=Runs(), runtime=lambda: "140.0")


def test_the_window_runtime_comes_only_from_the_setup_folder_and_unchanged(kit: Path) -> None:
    content = b"installer"
    digest = hashlib.sha256(content).hexdigest()
    with pytest.raises(ws.Refused, match="does not hold it"):
        ws.provide_runtime(kit, None, Runs(), lambda: None)
    (kit / "webview2").mkdir()
    (kit / "webview2" / ws.RUNTIME).write_bytes(b"other")
    with pytest.raises(ws.Refused, match="changed"):
        ws.provide_runtime(kit, digest, Runs(), lambda: None)
    (kit / "webview2" / ws.RUNTIME).write_bytes(content)
    run = Runs()
    ws.provide_runtime(kit, digest, run, lambda: "140.0" if run.commands else None)
    assert run.commands == [[str(kit / "webview2" / ws.RUNTIME), "/silent", "/install"]]
    with pytest.raises(ws.Refused, match="could not be installed"):
        ws.provide_runtime(kit, digest, Runs(1), lambda: None)


def test_a_package_with_too_long_names_is_not_built(tmp_path: Path) -> None:
    (tmp_path / "short").write_text("x")
    assert windows_kit.check_lengths(tmp_path) == 5
    folder = tmp_path / ("a" * 100) / ("b" * 100)
    folder.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="Too long"):
        windows_kit.check_lengths(tmp_path)


def test_install_and_removal_use_the_same_names() -> None:
    scripts = [(ROOT / "scripts/packaging/alpha" / name).read_text() for name in ("Install.ps1", "Uninstall.ps1")]
    for text in scripts:
        assert r'"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$title"' in text
        assert "$title = 'Innovative Office AI (Preview)'" in text
        assert "'DesktopDirectory'" in text
    # Office files from elsewhere stay closed (ADR 0003), so no file type may be taken over.
    assert not any(r"Software\Classes" in text for text in scripts)
