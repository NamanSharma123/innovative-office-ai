"""Real symbolic links against every place that must not follow them (SR-07, SR-21, SR-05).

Needs permission to create symbolic links (Windows Developer Mode or elevation). Skips are NOT RUN.
"""

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from core import document_views, runtime, ui_assets
from core.document_access import GRANTS, AccessError, GrantStore, validate_document_path
from core.private_dirs import PrivateDirectoryError, ensure_private_directory
from ioai_launcher.profile_dirs import remove_stale_profiles
from jobs.kinds import prune_backups


def symlink(link: Path, target: Path | str, directory: bool = False) -> Path:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError:
        pytest.skip("NOT RUN: this account may not create symbolic links")
    return link


@pytest.fixture
def layout(tmp_path: Path) -> tuple[Path, Path]:
    """A folder the user works in, and one the application must not reach through a link."""
    allowed, outside = tmp_path / "allowed", tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")
    (outside / "private.docx").write_bytes(b"TOP-SECRET")
    return allowed, outside


def refused(path: Path | str) -> str:
    with pytest.raises(AccessError) as error:
        validate_document_path(str(path))
    return error.value.code


def test_links_cannot_disguise_or_escape(layout: tuple[Path, Path]) -> None:
    """TEST-NAT-02"""
    allowed, outside = layout
    # A document-looking name pointing at another kind of file.
    assert refused(symlink(allowed / "notes.docx", outside / "secret.txt")) == "link"
    # A relative target that climbs out of the folder.
    assert refused(symlink(allowed / "up.docx", Path("..") / "outside" / "private.docx")) == "link"
    # A linked folder in the middle of an otherwise ordinary path.
    folder = symlink(allowed / "shared", outside, directory=True)
    assert refused(folder / "private.docx") == "link"
    # A chain, and a link whose target does not exist.
    second = symlink(allowed / "second.docx", allowed / "up.docx")
    assert refused(second) == "link"
    assert refused(symlink(allowed / "dangling.docx", outside / "absent.docx")) == "link"


def test_nothing_is_examined_beneath_a_linked_folder(
    layout: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-NAT-02: the walk stops at the link, so its target (possibly a network share) is never followed."""
    allowed, outside = layout
    folder = symlink(allowed / "shared", outside, directory=True)
    examined: list[Path] = []
    original = Path.is_symlink

    def record(path: Path) -> bool:
        examined.append(path)
        return original(path)

    monkeypatch.setattr(Path, "is_symlink", record)
    assert refused(folder / "private.docx") == "link"
    assert examined[-1] == folder
    assert not any(folder in path.parents for path in examined)


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
def test_a_link_to_a_network_share_is_refused_without_following_it(
    layout: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-NAT-02: the target is a reserved documentation address; following it would block or fail."""
    allowed, _ = layout
    folder = symlink(allowed / "remote", r"\\192.0.2.1\share", directory=True)

    def must_not_resolve(*_: Any, **__: Any) -> Path:
        raise AssertionError("the link target was followed")

    monkeypatch.setattr(Path, "resolve", must_not_resolve)
    assert refused(folder / "a.docx") == "link"


def test_a_file_swapped_for_a_link_after_the_grant_is_refused(layout: tuple[Path, Path]) -> None:
    """TEST-NAT-02: time-of-check protection at the next use."""
    allowed, outside = layout
    document = allowed / "report.docx"
    document.write_bytes(b"mine")
    store = GrantStore()
    grant = store.grant(str(document))
    document.unlink()
    symlink(document, outside / "private.docx")
    with pytest.raises(AccessError, match="link"):
        store.resolve(grant.document_id)


def test_a_folder_swapped_for_a_link_after_the_grant_is_refused(layout: tuple[Path, Path]) -> None:
    """TEST-NAT-02"""
    allowed, outside = layout
    folder = allowed / "work"
    folder.mkdir()
    (folder / "private.docx").write_bytes(b"mine")
    store = GrantStore()
    grant = store.grant(str(folder / "private.docx"))
    (folder / "private.docx").unlink()
    folder.rmdir()
    symlink(folder, outside, directory=True)
    with pytest.raises(AccessError, match="link"):
        store.resolve(grant.document_id)


@pytest.fixture
def clean_picker() -> Iterator[None]:
    yield
    document_views.set_file_picker(None)
    GRANTS.clear()


@pytest.mark.usefixtures("clean_picker")
def test_the_picker_api_refuses_a_chosen_link(session: runtime.Session, layout: tuple[Path, Path]) -> None:
    """TEST-NAT-05"""
    allowed, outside = layout
    link = symlink(allowed / "chosen.docx", outside / "private.docx")
    document_views.set_file_picker(lambda: str(link))
    meta: dict[str, Any] = {
        "HTTP_HOST": session.authority, "HTTP_ORIGIN": session.origin,
        "HTTP_AUTHORIZATION": f"Bearer {session.token}",
    }
    response = Client().post("/api/v1/documents/pick/", data="{}", content_type="application/json", **meta)
    assert response.status_code == 400
    assert b"private" not in response.content and b"TOP-SECRET" not in response.content


def test_application_folders_do_not_follow_links(layout: tuple[Path, Path], tmp_path: Path) -> None:
    """TEST-SEC-09: private folders, UI bundle, profile cleanup and backup pruning."""
    allowed, outside = layout
    with pytest.raises(PrivateDirectoryError, match="not_a_plain_directory"):
        ensure_private_directory(symlink(tmp_path / "tmp", outside, directory=True))

    ui = allowed / "ui"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_bytes(b"<!doctype html>")
    symlink(ui / "assets" / "leak.js", outside / "secret.txt")
    with pytest.raises(ui_assets.UiBundleError):
        ui_assets.load_bundle(ui)

    profiles = allowed / "webview"
    profiles.mkdir()
    symlink(profiles / f"profile-{'0' * 32}", outside, directory=True)
    assert remove_stale_profiles(profiles) == 0

    backups = allowed / "backups"
    backups.mkdir()
    for day in range(1, 9):
        symlink(backups / f"app-202601{day:02d}T000000Z-00000000.sqlite3", outside / "secret.txt")
    prune_backups(backups)
    assert len(list(backups.iterdir())) == 8, "links are neither counted nor removed"
    assert sorted(path.name for path in outside.iterdir()) == ["private.docx", "secret.txt"]
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "TOP-SECRET"
