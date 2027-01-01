"""Picker grants and safe paths (SR-07)."""

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from core import document_access, document_views, runtime
from core.document_access import GRANTS, AccessError, GrantStore, validate_document_path

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
PICK = "/api/v1/documents/pick/"


def make(folder: Path, name: str = "report.docx") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"synthetic")
    return path


def refusal(raw: str) -> str:
    with pytest.raises(AccessError) as error:
        validate_document_path(raw)
    assert str(error.value) == error.value.code
    return error.value.code


def test_unicode_and_hindi_paths_are_accepted(tmp_path: Path) -> None:
    """TEST-NAT-02"""
    path = make(tmp_path / "दस्तावेज़ with spaces — ü", "रिपोर्ट २०२६.DOCX")
    assert validate_document_path(str(path)) == path.resolve()


def test_traversal_relative_missing_folder_and_type_are_refused(tmp_path: Path) -> None:
    """TEST-NAT-02"""
    path = make(tmp_path / "a")
    separator = os.sep
    assert refusal(f"{tmp_path}{separator}a{separator}..{separator}a{separator}report.docx") == "traversal"
    assert refusal(f"{tmp_path}{separator}a{separator}.{separator}report.docx") == "traversal"
    assert refusal("report.docx") == "not_absolute"
    assert refusal(str(path.with_name("absent.docx"))) == "not_found"
    assert refusal(str(make(tmp_path, "tool.exe"))) == "unsupported_type"
    (tmp_path / "folder.docx").mkdir()
    assert refusal(str(tmp_path / "folder.docx")) == "not_a_file"
    assert refusal("") == "invalid_path"
    assert refusal(str(path) + "\x00.docx") == "invalid_path"


@windows_only
@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (r"\\server\share\a.docx", "network_or_device_path"),
        (r"\\?\C:\a.docx", "network_or_device_path"),
        (r"\\.\PhysicalDrive0", "network_or_device_path"),
        ("//server/share/a.docx", "network_or_device_path"),
        (r"C:a.docx", "not_absolute"),
        (r"\Users\a.docx", "not_absolute"),
        (r"C:\data\a.txt:stream.docx", "invalid_name"),
        (r"C:\data\a.docx::$DATA", "invalid_name"),
        (r"C:\data\CON.docx", "invalid_name"),
        (r"C:\data\nul .docx", "invalid_name"),
        (r"C:\data\COM1\a.docx", "invalid_name"),
        (r"C:\data \a.docx", "invalid_name"),
        (r"C:\data.\a.docx", "invalid_name"),
        (r"C:\data\a?.docx", "invalid_name"),
    ],
)
def test_windows_special_paths_are_refused(raw: str, code: str) -> None:
    """TEST-NAT-02"""
    assert refusal(raw) == code


def test_network_drives_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-NAT-02: drive-type answer is simulated; no network drive is available here."""
    monkeypatch.setattr(document_access, "_on_network_drive", lambda _root: True)
    if sys.platform == "win32":
        assert refusal(str(make(tmp_path))) == "network_or_device_path"


@windows_only
def test_junctions_are_refused(tmp_path: Path) -> None:
    """TEST-NAT-02"""
    make(tmp_path / "real")
    link = tmp_path / "linked"
    result = subprocess.run(  # noqa: S603 - fixed arguments, test-created paths
        ["cmd.exe", "/c", "mklink", "/J", str(link), str(tmp_path / "real")],  # noqa: S607
        capture_output=True, check=False,
    )
    assert result.returncode == 0
    assert refusal(str(link / "report.docx")) == "link"


def test_file_symlinks_are_refused(tmp_path: Path) -> None:
    """TEST-NAT-02"""
    target = make(tmp_path)
    link = tmp_path / "alias.docx"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("NOT RUN: this account may not create symbolic links")
    assert refusal(str(link)) == "link"


def test_grants_are_opaque_rechecked_and_bounded(tmp_path: Path) -> None:
    """TEST-NAT-02"""
    store = GrantStore(capacity=2)
    path = make(tmp_path)
    grant = store.grant(str(path))
    assert grant.name == "report.docx" and "report" not in grant.document_id and len(grant.document_id) >= 32
    assert store.resolve(grant.document_id) == path.resolve()
    replacement = make(tmp_path, "other.docx")
    replacement.replace(path)
    with pytest.raises(AccessError, match="file_changed"):
        store.resolve(grant.document_id)
    path.unlink()
    with pytest.raises(AccessError, match="not_found"):
        store.resolve(grant.document_id)
    make(tmp_path)
    newer = [store.grant(str(path)) for _ in range(2)]
    with pytest.raises(AccessError, match="unknown_document"):
        store.resolve(grant.document_id)
    assert store.resolve(newer[1].document_id)
    store.clear()
    with pytest.raises(AccessError, match="unknown_document"):
        store.resolve(newer[1].document_id)


@pytest.fixture
def pick(session: runtime.Session) -> Iterator[Any]:
    def call(**meta: str) -> Any:
        headers: dict[str, Any] = {
            "HTTP_HOST": session.authority, "HTTP_ORIGIN": session.origin,
            "HTTP_AUTHORIZATION": f"Bearer {session.token}", **meta,
        }
        return Client().post(PICK, data="{}", content_type="application/json", **headers)

    yield call
    document_views.set_file_picker(None)
    GRANTS.clear()


def test_picker_is_unavailable_without_the_desktop_shell(pick: Any) -> None:
    """TEST-NAT-05"""
    assert pick().status_code == 503


def test_picker_returns_an_id_and_name_never_a_path(pick: Any, tmp_path: Path) -> None:
    """TEST-NAT-05"""
    path = make(tmp_path / "private-folder-name")
    document_views.set_file_picker(lambda: str(path))
    response = pick()
    assert response.status_code == 200
    body = response.json()
    assert body["selected"] is True and body["document"]["name"] == "report.docx"
    assert "private-folder-name" not in response.content.decode()
    assert GRANTS.resolve(body["document"]["id"]) == path.resolve()
    document_views.set_file_picker(lambda: None)
    assert pick().json() == {"selected": False, "document": None}


def test_picker_refuses_unsafe_choices_and_concurrent_dialogs(pick: Any) -> None:
    """TEST-NAT-05"""
    document_views.set_file_picker(lambda: r"\\server\share\a.docx" if sys.platform == "win32" else "//s/a.docx")
    refused = pick()
    assert refused.status_code == 400 and b"server" not in refused.content
    nested: list[int] = []

    def reentrant() -> None:
        nested.append(pick().status_code)

    document_views.set_file_picker(reentrant)
    assert pick().status_code == 200
    assert nested == [429]


@pytest.mark.parametrize(
    ("meta", "status"),
    [({"HTTP_AUTHORIZATION": ""}, 401), ({"HTTP_ORIGIN": "http://evil.test"}, 403), ({"HTTP_ORIGIN": ""}, 403)],
)
def test_picker_cannot_be_opened_without_session_and_origin(pick: Any, meta: dict[str, str], status: int) -> None:
    """TEST-NAT-05: no dialog appears for a refused request."""
    opened: list[int] = []
    document_views.set_file_picker(lambda: opened.append(1))
    assert pick(**meta).status_code == status
    assert opened == []


@pytest.mark.parametrize("save", [False, True])
def test_special_ancestor_refused_before_any_descendant_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: bool,
) -> None:
    from types import SimpleNamespace

    parent = tmp_path / "redirected"
    parent.mkdir()
    child = parent / "below"
    path = child / "file.docx"
    original = Path.lstat

    def metadata(item: Path) -> Any:
        assert item not in (child, path)
        if item == parent:
            return SimpleNamespace(st_file_attributes=0x400, st_reparse_tag=0x80000017)
        return original(item)

    monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(AccessError, match="special_file"):
        if save:
            document_access.validate_output_path(str(path), ".docx")
        else:
            validate_document_path(str(path))


def test_missing_output_directory_is_still_not_found(tmp_path: Path) -> None:
    with pytest.raises(AccessError, match="not_found"):
        document_access.validate_output_path(str(tmp_path / "missing" / "report.docx"), ".docx")


def test_a_reused_file_number_is_still_another_file(tmp_path: Path) -> None:
    """TEST-NAT-02: Linux may give a new file the number of the one just deleted."""
    store = GrantStore()
    for _ in range(20):
        path = make(tmp_path)
        grant = store.grant(str(path))
        time.sleep(0.02)
        path.unlink()
        make(tmp_path)
        with pytest.raises(AccessError, match="file_changed"):
            store.resolve(grant.document_id)
        path.unlink()
