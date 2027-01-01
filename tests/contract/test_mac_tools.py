"""Editor tools of the Mac editor without the engine: what is accepted, what is refused, and what is written.

tests/native/test_mac_tools.py runs the same tools with the real engine."""

import io
import zipfile

import pytest

from engine import mac_charts, mac_formula, mac_live, mac_sheets, mac_slides, mac_tools
from engine import mac_rewrite as rewrite
from engine.validator import _is_recording, validate_file

ZERO = [0, 0, 0, 0]


def workbook(rows: list[list[object]]) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def deck(slides: int = 2) -> bytes:
    from pptx import Presentation

    show = Presentation()
    for number in range(slides):
        show.slides.add_slide(show.slide_layouts[1]).shapes.title.text = f"Slide {number + 1}"
    out = io.BytesIO()
    show.save(out)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["writer", "sheets", "slides"])
def test_steps_of_a_tool_cannot_be_requested(kind: str) -> None:
    for name in ("mark", "updateindex", "raw", "script"):
        assert not mac_live.LiveInput(data={"kind": kind, "operation": name}).is_valid(), name


def test_a_step_that_shares_its_name_with_a_command_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    class Open:
        kind = "writer"

    monkeypatch.setitem(mac_live._sessions, "a" * 32, Open())
    form = mac_live.LiveInput(data={"kind": "writer", "operation": "top", "document": "a" * 32})
    assert form.is_valid()
    with pytest.raises(ValueError):
        mac_live.dispatch(form.validated_data)


@pytest.mark.parametrize(
    "target",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "vnd.sun.star.script:x?language=Basic",
        "https://user@host/",
        "https://",
        "http://a b/",
        "mailto:a@b?attach=/etc/passwd",
        "mailto:nobody",
        "//host/x",
        "",
        "https://\u0905.in/",
        "smb://host/x",
    ],
)
def test_links_name_only_web_pages_and_mail(target: str) -> None:
    with pytest.raises(ValueError):
        mac_live.encode("writer", "link", f"Text\n{target}", ZERO)


def test_a_good_link_is_passed_on() -> None:
    _, data = mac_live.encode("writer", "link", "Our page\nhttps://example.com/a", ZERO)
    assert b"https://example.com/a" in data


@pytest.mark.parametrize(
    ("kind", "op", "text", "box"),
    [
        ("writer", "spacing", "", [9, 0, 0, 0]),
        ("writer", "shade", "", [99, 0, 0, 0]),
        ("writer", "equation", "\u0905", ZERO),
        ("writer", "equation", "", ZERO),
        ("writer", "boxed", "a\nb", ZERO),
        ("writer", "columnsection", "", [9, 0, 0, 0]),
        ("writer", "formula", "=1", ZERO),
        ("sheets", "goto", "$Sheet1.A1", ZERO),
        ("sheets", "goto", "A1048577", ZERO),
        ("sheets", "goto", "XFE1", ZERO),
        ("sheets", "rowheight", "", [20, 0, 0, 0]),
        ("sheets", "fillseries", "", [0, 0, 0, 0]),
        ("sheets", "autofill", "A1:B2", ZERO),
        ("sheets", "nameit", "A1\n$x", ZERO),
        ("sheets", "nameit", "SUM\n$x", ZERO),
        ("sheets", "nameit", "a b\n$x", ZERO),
        ("sheets", "movesheet", "other", [1, 0, 0, 0]),
        ("sheets", "movesheet", "", [1, 0, 0, 0]),
        ("slides", "goto", "A1", ZERO),
        ("slides", "background", "", ZERO),
    ],
)
def test_unexpected_arguments_are_refused(kind: str, op: str, text: str, box: list[int]) -> None:
    with pytest.raises(ValueError):
        mac_live.encode(kind, op, text, box)


@pytest.mark.parametrize(
    "text",
    [
        '=IF(A1>5,"Yes","No")',
        '=IFS(A1>5,"A",TRUE,"B")',
        '=SUMIFS(B1:B9,A1:A9,"x")',
        '=COUNTIFS(A1:A9,">5",B1:B9,"y")',
        "=HLOOKUP(1,A1:C3,2,FALSE)",
        "=PMT(0.01,12,1000)",
        "=Sheet1!A1+1",
        "='My sheet'!B2",
        '="a"&"b"',
        "=sum(a1:a9)",
        "=A1%",
    ],
)
def test_known_formulas_are_accepted(text: str) -> None:
    assert mac_formula.check(text, ["Sheet1", "My sheet"], []).startswith("=")


@pytest.mark.parametrize(
    "text",
    [
        '=WEBSERVICE("http://x")',
        '=HYPERLINK("http://x")',
        "=DDE(1)",
        '=CALL("x")',
        '=INDIRECT("A1")',
        "=Other!A1",
        "=unknown",
        "='file:///etc/passwd'#$Sheet1.A1",
        "=[book.xlsx]Sheet1!A1",
        "=SUM(A1",
        "=A1)",
        "SUM(A1)",
        "=",
        "=1;\n2",
        '="open',
        "=cmd|' /C calc'!A0",
        "=" + "(" * 31 + "1" + ")" * 31,
    ],
)
def test_other_formulas_are_refused(text: str) -> None:
    with pytest.raises(ValueError):
        mac_formula.check(text, ["Sheet1"], [])


def test_rules_for_cells_decide_before_the_engine_is_asked() -> None:
    data = workbook([[1, 2], [3, 4], [5, 6]])
    data = mac_sheets.validation(data, 0, "A1:A3", 1, "Yes, No")
    data = mac_sheets.validation(data, 0, "B1:B3", 2, "1,10")
    protected, rules = mac_sheets.guards(data)
    assert protected == set() and len(rules) == 2
    assert mac_sheets.allowed(rules, 0, "A2", "yes") and mac_sheets.allowed(rules, 0, "A2", "")
    assert not mac_sheets.allowed(rules, 0, "A2", "Maybe")
    assert not mac_sheets.allowed(rules, 0, "A1", "Yes\t11")  # a pasted block is checked cell by cell
    assert mac_sheets.allowed(rules, 0, "C1", "anything") and mac_sheets.allowed(rules, 1, "A1", "anything")
    assert not mac_sheets.allowed(rules, 0, "B1", "=1+1")
    dates = mac_sheets.guards(mac_sheets.validation(data, 0, "C1", 3, "2026-01-01,2026-12-31"))[1]
    assert mac_sheets.allowed(dates, 0, "C1", "2026-06-15") and not mac_sheets.allowed(dates, 0, "C1", "2027-01-01")
    locked = mac_sheets.guards(mac_sheets.protect(data, 0, 1))[0]
    assert locked == {0} and mac_sheets.guards(workbook([[1]])) == (set(), [])
    for bad in ('a"b', "", ",".join(map(str, range(41)))):
        with pytest.raises(ValueError):
            mac_sheets.validation(data, 0, "A1", 1, bad)


@pytest.mark.parametrize("kind", range(6))
def test_every_chart_kind_has_its_parts(kind: int, tmp_path) -> None:  # type: ignore[no-untyped-def]
    data = workbook([["", "North", "South"], [1, 4, 5], [2, 7, 3]])
    made = mac_charts.in_sheet(data, 0, "A1:C3", kind, kind % 4, 3, "Sales & more")
    with zipfile.ZipFile(io.BytesIO(made)) as file:
        xml = file.read("xl/charts/chart1.xml").decode()
    tags = {"column": "barChart", "bar": "barChart"}
    name = mac_charts.KINDS[kind]
    assert f"<c:{tags.get(name, name + 'Chart')}>" in xml
    assert "Sales &amp; more" in xml and "<c:legend>" in xml and '<c:showVal val="1"/>' in xml
    path = tmp_path / "chart.xlsx"
    path.write_bytes(made)
    assert validate_file(path).accepted
    with pytest.raises(ValueError):
        mac_charts.in_sheet(data, 0, "A1:C3", 6, 0, 0, "")


def test_recordings_must_be_what_their_name_says(tmp_path) -> None:  # type: ignore[no-untyped-def]
    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(40)
    data = mac_slides.add_media(deck(), 0, "a.wav", wav)
    path = tmp_path / "talk.pptx"
    path.write_bytes(data)
    result = validate_file(path)
    assert result.accepted, result.findings
    for name, content in (("a.wav", b"MZ" + bytes(60)), ("a.exe", wav), ("a.mp4", wav), ("a.mp3", b""), ("a", wav)):
        with pytest.raises(ValueError):
            mac_slides.add_media(deck(), 0, name, content)
    with pytest.raises(ValueError):
        mac_slides.add_media(deck(), 0, "a.wav", wav + bytes(mac_slides.MEDIA_LIMIT))


def test_the_document_check_accepts_recordings_only_where_they_belong(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert _is_recording("ppt/media/recording1.wav", "audio/wav")
    for name, kind in (
        ("ppt/media/a.wav", "video/mp4"),
        ("ppt/media/a.exe", "audio/wav"),
        ("word/media/a.wav", "audio/wav"),
        ("ppt/media/../a.wav", "audio/wav"),
        ("ppt/embeddings/a.wav", "audio/wav"),
        ("ppt/media/a.wav", "application/octet-stream"),
    ):
        assert not _is_recording(name, kind), (name, kind)
    parts = rewrite.unpack(deck())
    slide = parts["ppt/slides/slide1.xml"].decode()
    for action in (
        "ppaction://program",
        "ppaction://macro?name=x",
        "ppaction://mediax",
        "ppaction://media?file=/etc/x",
    ):
        link = f'<a:hlinkClick xmlns:r="{mac_sheets.R}" r:id="" action="{action}"/>'
        parts["ppt/slides/slide1.xml"] = (
            slide.replace("</p:cNvPr>", link + "</p:cNvPr>", 1)
            .replace('name="Title 1"/>', f'name="Title 1">{link}</p:cNvPr>', 1)
            .encode()
        )
        assert action in parts["ppt/slides/slide1.xml"].decode()
        path = tmp_path / "bad.pptx"
        path.write_bytes(rewrite.package(parts))
        assert not validate_file(path).accepted, action


def test_sections_notes_and_timing_are_kept_in_the_file() -> None:
    data = mac_slides.write_sections(deck(3), ["", "Middle", ""])
    assert mac_slides.read_sections(data) == ["Start", "Middle", ""]
    data = mac_slides.write_notes(data, 1, "<b>& \u0928\u092e\u0938\u094d\u0924\u0947")
    assert mac_slides.read_notes(rewrite.unpack(data), 1) == "<b>& \u0928\u092e\u0938\u094d\u0924\u0947"
    data = mac_slides.timing(data, 1, 12)
    assert [item["seconds"] for item in rewrite.effects(data)] == [0, 12, 0]
    for bad in (-1, 601):
        with pytest.raises(ValueError):
            mac_slides.timing(data, None, bad)
    with pytest.raises(ValueError):
        mac_slides.write_notes(data, 9, "x")


def test_own_text_files_start_a_document_and_never_a_formula() -> None:
    assert mac_live._plain("sheets", ".csv", b'a,"b,c"\r\n1,2\r\n') == "a\tb,c\n1\t2"
    assert mac_live._plain("writer", ".txt", "\ufeffone\r\ntwo\r\n".encode()) == "one\ntwo"
    for bad in ("=1+1,2", '"a\tb"', "+cmd,1", "@x"):
        with pytest.raises(ValueError):
            mac_live._plain("sheets", ".csv", bad.encode())


def test_spelling_languages_are_fixed() -> None:
    from engine import mac_spelling

    for language in ("xx", "../en", ""):
        with pytest.raises(ValueError):
            mac_spelling.check("text", language)
    with pytest.raises(ValueError):
        mac_spelling.check("a" * 200_001, "en")


def test_every_tool_belongs_to_an_editor() -> None:
    names = set(mac_live.LiveInput().fields["operation"].choices)
    for kind in mac_tools.TOOLS:
        assert mac_tools.TOOLS[kind] | mac_tools.COMMANDS[kind] <= names
        assert not mac_tools.INTERNAL[kind] & (
            mac_live._ALLOWED[kind] | mac_tools.COMMANDS[kind] | mac_tools.TOOLS[kind]
        )
