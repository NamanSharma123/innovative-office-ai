"""Macro-bearing documents (addendum 001): recognised and inventoried, never executed, never parsed beyond containers.

Real LibreOffice-written files are used for ODF (Basic modules) and for the macro-enabled OOXML containers. LibreOffice
cannot author VBA projects, and no Microsoft Office is available, so VBA structure is tested with STAND-IN project
blobs (arbitrary bytes). That tests the container rules; it says nothing about VBA semantics or compatibility.
"""

import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from link_fixtures import _odf
from test_engine_real import ENGINE, fixture
from test_validator import codes, modified

from core.private_dirs import ensure_private_directory
from engine.profile import SETTINGS
from engine.validator import validate_file

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
PERMISSIVE = (
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "0"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "false"),
)
VBA_REL = "http://schemas.microsoft.com/office/2006/relationships/vbaProject"
SIGNATURE_REL = "http://schemas.microsoft.com/office/2006/relationships/vbaProjectSignature"


def basic_stand_in(folder: Path) -> Path:
    """An ODS file with one harmless Basic module, laid out as LibreOffice lays it out."""
    table = '<office:spreadsheet><table:table table:name="A"/></office:spreadsheet>'
    plain = _odf(folder / "plain.ods", "application/vnd.oasis.opendocument.spreadsheet", table)
    parts = {
        "Basic/script-lc.xml": ('<library:libraries xmlns:library="http://openoffice.org/2000/library">'
                                '<library:library library:name="Standard" library:link="false"/></library:libraries>'),
        "Basic/Standard/script-lb.xml": ('<library:library xmlns:library="http://openoffice.org/2000/library"'
                                         ' library:name="Standard"><library:element library:name="Module1"/>'
                                         "</library:library>"),
        "Basic/Standard/Module1.xml": ('<script:module xmlns:script="http://openoffice.org/2000/script" '
                                       'script:name="Module1" script:language="StarBasic">Sub Main\nEnd Sub'
                                       "</script:module>"),
    }
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(folder / "macro.ods", "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "META-INF/manifest.xml":
                entries = "".join(f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type="text/xml"/>'
                                  for name in parts)
                data = data.replace(b"</manifest:manifest>", entries.encode() + b"</manifest:manifest>")
            target.writestr(info, data)
        for name, text in parts.items():
            target.writestr(name, text)
    return folder


@pytest.fixture(scope="module")
def macro_files(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Documents written by the real LibreOffice, each carrying one synthetic, harmless Basic module."""
    work = ensure_private_directory(tmp_path_factory.mktemp("macro") / "w")
    if ENGINE.state != "available":
        # Without LibreOffice for Windows: the same parts, written by hand, for the tests of other files.
        yield basic_stand_in(work)
        return
    assert SETTINGS
    result = fixture(work, "make_macro_formats", PERMISSIVE, folder=str(work))
    assert set(result.values()) == {"stored"}, result
    yield work


@pytest.mark.parametrize("suffix", ["ods", "odt", "odp"])
def test_odf_documents_with_basic_macros_are_inventoried_when_allowed_and_refused_otherwise(
    macro_files: Path, suffix: str
) -> None:
    """TEST-MAC-01"""
    path = macro_files / f"macro.{suffix}"
    assert "macro" in codes(validate_file(path))
    allowed = validate_file(path, allow_macros=True)
    assert allowed.accepted, allowed.findings
    assert allowed.macros["bearing"] is True and allowed.macros["signed"] is False
    names = {part["name"]: part for part in allowed.macros["parts"]}
    assert "Basic/Standard/Module1.xml" in names and names["Basic/Standard/Module1.xml"]["kind"] == "basic"
    assert all(len(part["sha256"]) == 64 and part["size"] > 0 for part in allowed.macros["parts"])


@pytest.mark.parametrize("suffix", ["xlsm", "docm", "pptm"])
def test_macro_enabled_containers_written_by_libreoffice(macro_files: Path, suffix: str) -> None:
    """TEST-MAC-02: refused by default; accepted when allowed. LibreOffice wrote no VBA project, so none is reported."""
    path = macro_files / f"macro.{suffix}"
    assert "macro" in codes(validate_file(path))
    allowed = validate_file(path, allow_macros=True)
    assert allowed.accepted, allowed.findings
    assert allowed.macros["bearing"] is False and allowed.macros["parts"] == []


def with_vba(source: Path, target: Path, *, signature: bool = False, owner: str = "xl/workbook.xml") -> Path:
    """Adds a STAND-IN VBA project (and optionally a signature) with the relationships Excel writes."""
    with zipfile.ZipFile(source) as archive:
        types = archive.read("[Content_Types].xml").decode()
        rels = archive.read("xl/_rels/workbook.xml.rels").decode()
    types = types.replace("</Types>", (
        '<Override PartName="/xl/vbaProject.bin" ContentType="application/vnd.ms-office.vbaProject"/>'
        + ('<Override PartName="/xl/vbaProjectSignature.bin" '
           'ContentType="application/vnd.ms-office.vbaProjectSignature"/>' if signature else "") + "</Types>"
    ))
    link = f'<Relationship Id="rId77" Type="{VBA_REL}" Target="vbaProject.bin"/>'
    rels = rels.replace("</Relationships>", link + "</Relationships>")
    add: dict[str, bytes | str] = {"xl/vbaProject.bin": b"\xd0\xcf\x11\xe0 stand-in project " + bytes(300)}
    if signature:
        add["xl/vbaProjectSignature.bin"] = b"stand-in signature " + bytes(50)
        add["xl/_rels/vbaProject.bin.rels"] = (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{SIGNATURE_REL}" Target="vbaProjectSignature.bin"/></Relationships>'
        )
    replace: dict[str, bytes | str] = {"[Content_Types].xml": types}
    if owner == "xl/workbook.xml":
        replace["xl/_rels/workbook.xml.rels"] = rels
    else:
        add["xl/worksheets/_rels/sheet1.xml.rels"] = (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{VBA_REL}" Target="../vbaProject.bin"/></Relationships>'
        )
    return modified(source, target, add=add, replace=replace)


def test_a_vba_project_in_a_macro_enabled_workbook_is_inventoried(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-03"""
    path = with_vba(macro_files / "macro.xlsm", tmp_path / "vba.xlsm")
    assert "macro" in codes(validate_file(path))
    result = validate_file(path, allow_macros=True)
    assert result.accepted, result.findings
    assert result.macros["bearing"] is True and result.macros["signed"] is False
    assert [(p["name"], p["kind"]) for p in result.macros["parts"]] == [("xl/vbaProject.bin", "vba-project")]


def test_a_signature_part_is_recorded_but_not_verified(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-04: "signed" means a signature part exists. Verification is NOT done (NOT RUN)."""
    path = with_vba(macro_files / "macro.xlsm", tmp_path / "sig.xlsm", signature=True)
    result = validate_file(path, allow_macros=True)
    assert result.accepted and result.macros["signed"] is True
    assert {p["kind"] for p in result.macros["parts"]} == {"vba-project", "vba-signature"}


def test_a_vba_project_related_from_the_wrong_part_is_refused(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-05: only the main part may own the project."""
    path = with_vba(macro_files / "macro.xlsm", tmp_path / "wrong.xlsm", owner="xl/worksheets/sheet1.xml")
    assert not validate_file(path, allow_macros=True).accepted


def test_a_macro_enabled_package_under_a_macro_free_extension_is_refused_even_when_allowed(
    macro_files: Path, tmp_path: Path
) -> None:
    """TEST-MAC-06: a deceptive name is never accepted."""
    disguised = tmp_path / "disguised.xlsx"
    disguised.write_bytes((macro_files / "macro.xlsm").read_bytes())
    assert "macro" in codes(validate_file(disguised, allow_macros=True))


@pytest.mark.parametrize(("name", "kind", "expected"), [
    ("xl/macrosheets/sheet1.xml", "application/vnd.ms-excel.macrosheet+xml", "macro"),
    ("xl/embeddings/oleObject1.bin", "application/vnd.openxmlformats-officedocument.oleObject", "embedded_object"),
    ("xl/activeX/activeX1.xml", "application/vnd.ms-office.activeX+xml", "embedded_object"),
])
def test_legacy_macro_sheets_ole_and_activex_stay_refused_even_when_macros_are_allowed(
    macro_files: Path, tmp_path: Path, name: str, kind: str, expected: str
) -> None:
    """TEST-MAC-07: XLM macro sheets, OLE objects and ActiveX are unsupported and never accepted."""
    with zipfile.ZipFile(macro_files / "macro.xlsm") as archive:
        types = archive.read("[Content_Types].xml").decode()
    types = types.replace("</Types>", f'<Override PartName="/{name}" ContentType="{kind}"/></Types>')
    path = modified(macro_files / "macro.xlsm", tmp_path / "x.xlsm", add={name: b"<x/>"},
                    replace={"[Content_Types].xml": types})
    assert expected in codes(validate_file(path, allow_macros=True))


def test_odf_python_scripts_are_inventoried_and_other_script_languages_are_refused(
    macro_files: Path, tmp_path: Path
) -> None:
    """TEST-MAC-08: controlled Python is inventoried; BeanShell, JavaScript and others are not part of the stack."""
    python = modified(macro_files / "macro.ods", tmp_path / "py.ods", add={"Scripts/python/tool.py": "print(1)\n"})
    result = validate_file(python, allow_macros=True)
    assert result.accepted and "python" in {p["kind"] for p in result.macros["parts"]}
    other = modified(macro_files / "macro.ods", tmp_path / "bsh.ods", add={"Scripts/beanshell/x.bsh": "x"})
    assert not validate_file(other, allow_macros=True).accepted


def test_odf_event_bindings_are_counted_and_not_executed(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-09: an on-open binding is reported (the user is told it exists); nothing runs."""
    with zipfile.ZipFile(macro_files / "macro.ods") as archive:
        content = archive.read("content.xml").decode()
    listener = (
        '<office:event-listeners xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:script="urn:oasis:names:tc:opendocument:xmlns:script:1.0" xmlns:xlink="http://www.w3.org/1999/xlink">'
        '<script:event-listener script:language="ooo:script" script:event-name="dom:load" '
        'xlink:href="vnd.sun.star.script:Standard.Module1.Hello?language=Basic&amp;location=document"/>'
        "</office:event-listeners>"
    )
    marker = content.index("<office:body")
    path = modified(macro_files / "macro.ods", tmp_path / "ev.ods",
                    replace={"content.xml": content[:marker] + listener + content[marker:]})
    result = validate_file(path, allow_macros=True)
    assert result.accepted, result.findings
    assert result.macros["events"] == 1
    assert "macro" in codes(validate_file(path))


def test_a_macro_document_with_an_external_link_is_still_refused_when_macros_are_allowed(
    macro_files: Path, tmp_path: Path
) -> None:
    """TEST-MAC-10: allowing macros does not relax anything else."""
    with zipfile.ZipFile(macro_files / "macro.odt") as archive:
        content = archive.read("content.xml").decode()
    link = (
        '<draw:frame xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink"><draw:image xlink:href="http://canary.example/x.png"/></draw:frame>'
    )
    marker = content.index("<office:body")
    path = modified(macro_files / "macro.odt", tmp_path / "link.odt",
                    replace={"content.xml": content[:marker] + link + content[marker:]})
    assert "external_reference" in codes(validate_file(path, allow_macros=True))


OVERRIDE = (
    '<Override PartName="/xl/worksheets/vbaProject1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
)
RELATION = (
    '<Relationship Id="rId99" Target="worksheets/vbaProject1.xml" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
)


def test_a_part_merely_named_like_a_vba_project_is_scanned_normally(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-07 (review 4, NEW-1): a name containing "vbaproject" must not skip the content checks."""
    source = macro_files / "macro.xlsm"
    with zipfile.ZipFile(source) as archive:
        types = archive.read("[Content_Types].xml").decode()
        rels = archive.read("xl/_rels/workbook.xml.rels").decode()
    sheet = (
        '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1"><c r="A1"><f>WEBSERVICE("http://canary.example/x")</f></c></row></sheetData></worksheet>'
    )
    path = modified(
        source, tmp_path / "named.xlsm",
        add={"xl/worksheets/vbaProject1.xml": sheet},
        replace={
            "[Content_Types].xml": types.replace("</Types>", OVERRIDE + "</Types>"),
            "xl/_rels/workbook.xml.rels": rels.replace("</Relationships>", RELATION + "</Relationships>"),
        },
    )
    result = validate_file(path, allow_macros=True)
    assert result.macros["parts"] == [] and not result.accepted, result.findings


def test_a_linked_basic_library_in_an_odf_document_is_refused(macro_files: Path, tmp_path: Path) -> None:
    """TEST-MAC-08 (review 4, NEW-2): library index files are checked; a link or external href is refused."""
    source = macro_files / "macro.ods"
    with zipfile.ZipFile(source) as archive:
        index = archive.read("Basic/script-lc.xml").decode()
    assert "<library:library" in index
    bad = index.replace("<library:library ", '<library:library library:link="true" xlink:href="file://host/share/" ', 1)
    path = modified(source, tmp_path / "linked.ods", replace={"Basic/script-lc.xml": bad})
    assert not validate_file(path, allow_macros=True).accepted


def test_an_odf_script_binding_to_application_scripts_is_refused_even_when_macros_are_allowed(
    macro_files: Path, tmp_path: Path
) -> None:
    """TEST-MAC-09 (review 4, NEW-3): only location=document script URLs are tolerated, and only with macro parts."""
    source = macro_files / "macro.ods"
    with zipfile.ZipFile(source) as archive:
        content = archive.read("content.xml").decode()
    link = (
        '<text:p><text:a xlink:href="vnd.sun.star.script:Foo.Bar?language=Basic&amp;location=share">x</text:a></text:p>'
    )
    marker = "<table:table-cell"
    assert marker in content
    bad = content.replace(marker, f"{link}{marker}", 1) if "xmlns:xlink" in content else content
    path = modified(source, tmp_path / "share.ods", replace={"content.xml": bad})
    result = validate_file(path, allow_macros=True)
    assert not result.accepted
