"""TEST-WIN-01..03: the reported cause of a window that did not open."""

import os
from pathlib import Path

import pytest
from ioai_launcher import window_failure
from ioai_launcher.__main__ import HELP, error_text, show_error


def raised_from(filename: str) -> BaseException:
    """An exception whose traceback holds a frame of a file with this name."""
    try:
        exec(compile("raise RuntimeError('x')", filename, "exec"), {})
    except RuntimeError as error:
        return error
    raise AssertionError("nothing was raised")


def test_other_errors_keep_the_general_code(tmp_path: Path) -> None:
    assert window_failure.classify(raised_from("window.py"), tmp_path / "none.dll") == "window_failed"


@pytest.mark.parametrize("filename", ["clr.py", "netfx.py"])
def test_bridge_failure_without_a_mark(tmp_path: Path, filename: str) -> None:
    library = tmp_path / "Python.Runtime.dll"
    library.write_bytes(b"x")
    assert window_failure.classify(raised_from(filename), library) == "dotnet_bridge_failed"
    assert window_failure.classify(raised_from(filename), None) == "dotnet_bridge_failed"


@pytest.mark.skipif(os.name != "nt", reason="Zone.Identifier is an NTFS stream")
def test_downloaded_library_is_named_and_left_marked(tmp_path: Path) -> None:
    library = tmp_path / "Python.Runtime.dll"
    library.write_bytes(b"x")
    Path(f"{library}:Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=3\n")
    assert window_failure.classify(raised_from("netfx.py"), library) == "program_files_blocked"
    assert window_failure.marked_as_downloaded(library), "the mark must not be removed by the check"


@pytest.mark.parametrize("code", ["program_files_blocked", "dotnet_bridge_failed"])
def test_message_does_not_blame_webview2(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                         code: str) -> None:
    monkeypatch.setattr("sys.platform", "linux")  # prints the text instead of opening a message box
    show_error(code)
    text = capsys.readouterr().err
    assert code in text and "WebView2" not in text


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_failed_start_is_explained_in_plain_words(platform: str) -> None:
    for code in (*HELP, "window_failed"):
        heading, advice, last = error_text(code, platform).split("\n\n")
        assert heading == "Innovative Office AI could not run." and last == f"Error code: {code}"
        assert advice.endswith(".") and "_" not in advice
    assert error_text("unexpected", platform).count("\n\n") == 1
