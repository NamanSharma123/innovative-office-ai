"""The Mac's template service and the editor commands that change a finished file: what is accepted and what is refused.

The office engine is not started here. tests/native/test_mac_ribbon.py runs the same commands with the real one."""

import base64
import http.client
import io
import json
import re
import secrets
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import document_views, runtime
from engine import mac_checkpoints, mac_live, mac_rewrite, mac_slides, mac_templates, office_templates
from ioai_launcher.server import LocalServer

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the Mac editor's service")
ROOT = Path(__file__).resolve().parents[2]


def picture() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (960, 1230), "white").save(out, "PNG")
    return out.getvalue()


def letter(folder: Path, name: str = "cover-letter") -> bytes:
    folder.mkdir(exist_ok=True)
    path = folder / "input.docx"
    path.unlink(missing_ok=True)
    office_templates.write(folder, "writer", name)
    return path.read_bytes()


class Api:
    def __init__(self, session: runtime.Session, folder: Path, data: Path) -> None:
        self.session, self.folder, self.data = session, folder, data
        self.store = mac_templates.Store(data)
        self.proposed: list[str] = []

    def post(self, body: Any, token: str | None = None, path: str = "templates") -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.session.port, timeout=30)
        connection.request("POST", f"/api/v1/macos/{path}/", body=json.dumps(body), headers={
            "Authorization": f"Bearer {token or self.session.token}", "Origin": self.session.origin,
            "Content-Type": "application/json"})
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        assert str(self.folder) not in text and str(self.data) not in text
        return response.status, json.loads(text)


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Api]:
    folder = tmp_path / "documents"
    folder.mkdir()
    secret = secrets.token_bytes(32)
    monkeypatch.setattr(mac_checkpoints, "key", lambda _create: secret)
    server = LocalServer(tmp_path / "data")
    session = server.start()
    yield Api(session, folder.resolve(), tmp_path / "data")
    document_views.set_save_picker(None)
    document_views.set_signed_picker(None)
    assert server.stop()


def test_own_templates_are_encrypted_listed_renamed_exported_and_removed(
        api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    checked: list[str] = []
    # The validator needs the packaged sandbox; the native test runs the real one. Here only that it is asked matters.
    monkeypatch.setattr(mac_checkpoints, "validate", lambda kind, _payload: checked.append(kind))
    document = letter(tmp_path / "made")
    uid = api.store.add("writer", "Office letter", document, picture())
    stored = next((api.data / "templates").glob("*.template"))
    assert b"word/document.xml" not in stored.read_bytes() and b"Office letter" not in stored.read_bytes()
    status, reply = api.post({"operation": "list"})
    assert status == 200
    assert [(item["name"], item["template"]) for item in reply["templates"]] == [("Office letter", uid)]
    assert base64.b64decode(reply["templates"][0]["png"]).startswith(b"\x89PNG")
    hindi = "\u0926\u092b\u093c\u094d\u0924\u0930"
    assert api.post({"operation": "rename", "kind": "writer", "template": uid, "name": hindi})[1]["result"] == "ok"

    def picker(suffix: str, name: str = "") -> str:
        api.proposed.append(name)
        return str(api.folder / ("letter" + suffix))

    document_views.set_save_picker(picker)
    export = {"operation": "export", "kind": "writer", "template": uid}
    assert api.post(export)[1] == {"result": "ok", "name": "letter.docx"}
    assert (api.folder / "letter.docx").read_bytes() == document and api.proposed == [hindi]
    assert checked == ["writer"]
    # An existing file is never replaced.
    assert api.post(export)[1]["result"] == "refused"
    assert api.post({"operation": "remove", "kind": "writer", "template": uid})[1]["result"] == "ok"
    assert api.post({"operation": "list"})[1]["templates"] == []


def test_wrong_requests_and_foreign_files_are_refused(api: Api, tmp_path: Path) -> None:
    uid = api.store.add("writer", "Letter", letter(tmp_path / "made"), picture())
    assert api.post({"operation": "list"}, token="0" * 64)[0] == 401
    for wrong in ({"operation": "open"}, {"operation": "remove", "template": "../../secret"},
                  {"operation": "list", "kind": "pdf"}, {"operation": "rename", "template": uid, "name": "x" * 61}):
        assert api.post(wrong)[0] == 400, wrong
    for refused in ({"operation": "remove", "kind": "sheets", "template": uid}, {"operation": "remove"},
                    {"operation": "rename", "template": uid, "name": "a/b"},
                    {"operation": "export", "template": "a" * 32}):
        assert api.post(refused)[1]["result"] in ("refused", "failed"), refused
    # A file this Mac's editor did not write is not read into a template, whatever it contains.
    (api.folder / "other.docx").write_bytes(letter(tmp_path / "made", "invoice"))
    document_views.set_signed_picker(lambda _suffix: str(api.folder / "other.docx"))
    assert api.post({"operation": "import", "kind": "writer"})[1] == {"result": "unknown"}
    document_views.set_signed_picker(lambda _suffix: None)
    assert api.post({"operation": "import", "kind": "writer"})[1] == {"result": "cancelled"}


def test_a_changed_or_moved_template_file_is_not_opened(api: Api, tmp_path: Path) -> None:
    document = letter(tmp_path / "made")
    first, second = (api.store.add("writer", name, document, picture()) for name in ("One", "Two"))
    folder = api.data / "templates"
    one, two = folder / f"writer-{first}.template", folder / f"writer-{second}.template"
    two.write_bytes(one.read_bytes())  # a valid file under another identity
    one.write_bytes(one.read_bytes()[:-1] + b"\0")
    reply = api.post({"operation": "list"})[1]
    assert (reply["templates"], reply["blocked"]) == ([], 2)
    with pytest.raises(ValueError):
        api.store.read("writer", second)


def test_there_is_a_limit_to_the_number_of_templates(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mac_templates, "LIMIT", 1)
    document = letter(tmp_path / "made")
    api.store.add("writer", "One", document, picture())
    with pytest.raises(ValueError):
        api.store.add("writer", "Two", document, picture())


def test_live_requests_name_a_template_and_never_a_file(api: Api) -> None:
    for wrong in ("../resume", "Resume", "resume.docx", "/etc/passwd", "a" * 33 + "1"):
        assert api.post({"kind": "writer", "operation": "start", "template": wrong}, path="live")[0] == 400, wrong


def test_the_gallery_offers_exactly_the_templates_that_exist() -> None:
    source = (ROOT / "apps/frontend/src/lib/officeTemplates.ts").read_text(encoding="utf-8")
    for kind, names in office_templates.IDS.items():
        listed = [name for block in re.findall(rf"list\('{kind}', '[^']+', \{{(.*?)\}}\)", source, re.DOTALL)
                  for name in re.findall(r"'?([a-z][a-z-]*)'?: '", block)]
        assert sorted(listed) == sorted(names)
        for name in names:
            assert (ROOT / f"apps/frontend/src/assets/templates/{name}.png").read_bytes().startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        office_templates.write(ROOT, "writer", "../resume")


def test_ink_is_digits_within_limits() -> None:
    assert mac_live.encode("writer", "ink", "1 2 3 4;5 6 7 8", [2, 1, 0, 0])[1] == b"1 2 3 4;5 6 7 8"
    for wrong in ("", "1 2", "1 2 3", "1 2 3 x", "1 2 3 -4", "1 2 3 50001", "1 2 3 4;", ";".join(["1 2 3 4"] * 61),
                  " ".join(["1"] * 1002), "1  2 3 4", "1 2 3 4\nsave 0"):
        with pytest.raises(ValueError):
            mac_live.encode("writer", "ink", wrong, [2, 1, 0, 0])
    for box in ([99, 1, 0, 0], [-1, 1, 0, 0], [1, 3, 0, 0]):
        with pytest.raises((ValueError, IndexError)):
            mac_live.encode("writer", "ink", "1 2 3 4", box)


def test_letters_need_a_clean_bounded_list() -> None:
    assert mac_rewrite.recipients("Name\tCity\nAsha\tPune\n\nRavi")[1] == [
        {"Name": "Asha", "City": "Pune"}, {"Name": "Ravi", "City": ""}]
    for wrong in ("", "Name", "Name,Name\na,b", "1x\na", "Name\na,b", "Name\n\u00abName\u00bb", "Name\n" + "a\n" * 51,
                  "Name\n" + "a" * 201, ",".join("abcdefghijklm") + "\n1"):
        with pytest.raises(ValueError):
            mac_rewrite.recipients(wrong)
    with pytest.raises(ValueError):
        mac_rewrite.join_pdfs([b"not a PDF"])


def test_margins_change_only_the_document_part(tmp_path: Path) -> None:
    before = letter(tmp_path / "made")
    after = mac_rewrite.margins(before, 1)
    with zipfile.ZipFile(io.BytesIO(before)) as old, zipfile.ZipFile(io.BytesIO(after)) as new:
        assert old.namelist() == new.namelist()
        changed = [name for name in old.namelist() if old.read(name) != new.read(name)]
        assert changed == ["word/document.xml"]
        assert re.search(r'w:left="720"', new.read("word/document.xml").decode())
    for choice in (-1, 4):
        with pytest.raises(ValueError):
            mac_rewrite.margins(before, choice)


def test_transitions_and_animations_stay_valid_and_can_be_removed(tmp_path: Path) -> None:
    from pptx import Presentation

    deck = Presentation()
    for title in ("One", "Two"):
        deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = title
    path = tmp_path / "deck.pptx"
    deck.save(path)
    data = mac_rewrite.animate(mac_rewrite.transition(path.read_bytes(), None, 2), 1, 1)
    found = mac_rewrite.effects(data)
    assert [item["transition"] for item in found] == [2, 2] and found[0]["animations"] == 0 and found[1]["animations"]
    drawn = mac_rewrite.draw(data, 0, "3000 5000 3500 5600", 0xAD2525, 90)
    assert len(Presentation(io.BytesIO(drawn)).slides[0].shapes) == len(deck.slides[0].shapes) + 1
    clean = mac_rewrite.transition(mac_rewrite.animate(data, 1, 0), None, 0)
    assert mac_rewrite.effects(clean) == [{"transition": 0, "animations": 0, "seconds": 0}] * 2
    timed = mac_slides.timing(data, 0, 8)
    for choice in (3, 0):  # another transition, or none, keeps the time of the slide
        changed = mac_rewrite.effects(mac_rewrite.transition(timed, None, choice))
        assert [(item["transition"], item["seconds"]) for item in changed] == [(choice, 8), (choice, 0)]
    for call in (lambda: mac_rewrite.transition(data, 0, 6), lambda: mac_rewrite.animate(data, 0, 5),
                 lambda: mac_rewrite.transition(data, 9, 1), lambda: mac_rewrite.animate(b"not a file", 0, 1)):
        with pytest.raises((ValueError, zipfile.BadZipFile)):
            call()
