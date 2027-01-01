"""The component list of the Windows and Ubuntu packages names every program file, or says that it could not."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/packaging"))

import package_inventory as inventory  # noqa: E402

FOLDERS = {"PIL": "pillow", "pillow": "pillow", "_cffi_backend": "cffi", "sentencepiece": "sentencepiece"}


@pytest.mark.parametrize(("place", "owner"), [
    ("InnovativeOfficeAI.exe", "innovative-office-ai"), ("_internal/libioai-office.so", "innovative-office-ai"),
    ("_internal/ioai-office.dll", "innovative-office-ai"), ("_internal/PIL/_imaging.pyd", "pillow"),
    ("_internal/_cffi_backend.cp314-win_amd64.pyd", "cffi"), ("_internal/_ssl.pyd", "cpython"),
    ("_internal/python314.dll", "cpython"), ("_internal/python3.14/lib-dynload/_json.so", "cpython"),
    ("_internal/libcrypto-3-x64.dll", "cpython"), ("_internal/VCRUNTIME140_1.dll", "microsoft-visual-c-runtime"),
    ("_internal/sentencepiece.libs/msvcp140-1.dll", "sentencepiece"), ("_internal/tesseract/a.dll", "tesseract"),
    ("_internal/strange.dll", None),
])
def test_who_owns_a_file(place: str, owner: str | None) -> None:
    assert inventory.owner_of(Path(place), FOLDERS) == owner


def test_a_file_of_nobody_is_reported_and_the_engine_is_left_out(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inventory, "ubuntu_owner", lambda name: None)
    version = inventory.metadata.version
    # Only the computer that builds the package has PyInstaller.
    monkeypatch.setattr(inventory.metadata, "version", lambda name: "1" if name == "pyinstaller" else version(name))
    for name in ("_internal/strange.dll", "_internal/office-engine/own.dll", "InnovativeOfficeAI.exe"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"MZ..")
    listed = inventory.document(tmp_path, "0.1.0", "office-engine", "26.8.3", "windows-x64")
    values = [item["value"] for item in listed["metadata"]["properties"]]
    assert [value for value in values if "licence" not in value] == ["_internal/strange.dll"]
    assert {"django", "react", "cpython", "libreoffice"} <= {part["name"] for part in listed["components"]}
    (tmp_path / inventory.NAME).write_text(json.dumps(listed), encoding="utf-8")
    lacking = inventory.problems(tmp_path)
    assert "_internal/strange.dll" in lacking
    assert "NOTICE.md" in lacking
