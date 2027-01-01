"""TEST-PLAT-01..: the platform capability table tells the truth (ADR 0010 draft).

The launcher refuses a native window
where no adapter is registered."""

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


@pytest.mark.parametrize("name", [platform.MACOS_X64, platform.LINUX, platform.UNSUPPORTED])
def test_unimplemented_platforms_do_not_claim_security_capabilities(name: str) -> None:
    table = platform.capabilities(name)
    # Linux has the parser sandbox only (tests/security/test_linux_worker.py).
    expected = ["parser_sandbox"] if name == platform.LINUX else []
    assert [key for key in SECURITY if table[key].state == "available"] == expected
    assert table["desktop_shell"].state != "available" and not platform.can_open_window(name)
    assert table["editor_host"].state in {"blocked", "not_implemented"}


def test_arm64_shell_does_not_grant_editor_or_key_storage_support() -> None:
    assert platform.can_open_window(platform.WINDOWS)
    assert platform.can_open_window(platform.MACOS_ARM64)
    table = platform.capabilities(platform.MACOS_ARM64)
    assert [key for key in SECURITY if table[key].state == "available"] == ["parser_sandbox"]
    assert table["editor_host"].state == "blocked"
    assert table["credential_delivery"].state == "available"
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
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    text = platform.refusal_text()
    assert "macos-x64" in text and "--check" in text
    assert "/" not in text.replace("--check", "") and "\\" not in text


def test_the_platform_report_command_starts_nothing(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["--platform-report", "--data-dir", str(tmp_path / "never-created")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["platform"] in {*platform.KNOWN, platform.UNSUPPORTED}
    assert set(data["capabilities"]) == set(platform.CAPABILITIES)
    assert not (tmp_path / "never-created").exists()
