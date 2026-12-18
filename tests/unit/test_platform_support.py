"""TEST-PLAT-01..: the platform capability table tells the truth (ADR 0010 draft).

A platform is never reported as able to do a security-relevant thing because Python runs there: only Windows has
adapters today, every other platform says so, and the launcher refuses a window it cannot open."""

import json
from pathlib import Path

import pytest

from core import platform_support as platform
from ioai_launcher.__main__ import main

SECURITY = ("editor_isolation", "network_isolation", "parser_sandbox", "secret_protection", "engine_detection")


def test_every_platform_answers_every_capability() -> None:
    for name in (*platform.KNOWN, platform.UNSUPPORTED):
        table = platform.capabilities(name)
        assert set(table) == set(platform.CAPABILITIES), name
        assert all(item.state in {"available", "not_implemented", "blocked"} for item in table.values())
        assert all(item.state == "available" or item.reason for item in table.values()), name


@pytest.mark.parametrize("name", [platform.MACOS_ARM64, platform.MACOS_X64, platform.LINUX, platform.UNSUPPORTED])
def test_no_security_capability_is_claimed_outside_windows(name: str) -> None:
    table = platform.capabilities(name)
    assert [key for key in SECURITY if table[key].state == "available"] == []
    assert table["desktop_shell"].state != "available" and not platform.can_open_window(name)
    assert table["editor_host"].state in {"blocked", "not_implemented"}


def test_windows_is_the_only_platform_with_a_window_and_it_is_not_called_verified() -> None:
    assert platform.can_open_window(platform.WINDOWS)
    assert all(not platform.can_open_window(name) for name in platform.KNOWN if name != platform.WINDOWS)
    assert "tested" in (platform.capabilities(platform.MACOS_ARM64)["private_storage"].reason)


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [("win32", "AMD64", "windows"), ("darwin", "arm64", "macos-arm64"), ("darwin", "x86_64", "macos-x64"),
     ("linux", "x86_64", "linux"), ("freebsd14", "amd64", "unsupported")],
)
def test_platform_names(monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str) -> None:
    monkeypatch.setattr("sys.platform", system)
    monkeypatch.setattr("platform.machine", lambda: machine)
    assert platform.current() == expected


def test_the_refusal_text_is_fixed_and_carries_no_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    text = platform.refusal_text()
    assert "macos-arm64" in text and "--check" in text
    assert "/" not in text.replace("--check", "") and "\\" not in text


def test_the_platform_report_command_starts_nothing(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["--platform-report", "--data-dir", str(tmp_path / "never-created")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["platform"] in {*platform.KNOWN, platform.UNSUPPORTED}
    assert set(data["capabilities"]) == set(platform.CAPABILITIES)
    assert not (tmp_path / "never-created").exists()
