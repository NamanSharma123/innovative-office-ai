"""Bypass attempts described by internal security review 3 (findings H1 to H5, M1, M3, M4, L3), each with a control.

Every hostile package is built from nothing here, next to a minimal package that must be ACCEPTED, so a validator
that rejects everything cannot pass. A passing test is not a security boundary: it shows the structure checks.
"""

import random
import struct
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from link_fixtures import _odf, _xlink
from test_validator import ODS, ODT, codes, modified

from core.private_dirs import ensure_private_directory
from engine.validator import (
    DocumentRejected,
    Limits,
    prepare_for_opening,
    validate_file,
    validate_isolated,
)

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
OD = "application/vnd.openxmlformats-officedocument"
MAIN = {
    ".docx": ("word/document.xml", f"{OD}.wordprocessingml.document.main+xml", "w",
              "http://schemas.openxmlformats.org/wordprocessingml/2006/main", "document", "<w:body/>"),
    ".xlsx": ("xl/workbook.xml", f"{OD}.spreadsheetml.sheet.main+xml", "", "http://schemas.openxmlformats.org/"
              "spreadsheetml/2006/main", "workbook", "<sheets/>"),
    ".pptx": ("ppt/presentation.xml", f"{OD}.presentationml.presentation.main+xml", "p", "http://schemas.openxmlformats."
              "org/presentationml/2006/main", "presentation", ""),
}


def make(path: Path, parts: dict[str, bytes | str] | None = None, overrides: dict[str, str] | None = None,
         rels: dict[str, str] | None = None, root_extra: str = "") -> Path:
    """A minimal, valid OOXML package of the type named by the file extension, plus extra parts."""
    main, main_type, prefix, namespace, root, body = MAIN[path.suffix]
    tag = f"{prefix}:{root}" if prefix else root
    declaration = f'xmlns:{prefix}="{namespace}"' if prefix else f'xmlns="{namespace}"'
    types = [f'<Override PartName="/{main}" ContentType="{main_type}"/>']
    types += [f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in (overrides or {}).items()]
    files: dict[str, bytes | str] = {
        "[Content_Types].xml": (
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
            + "".join(types) + "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="{main}"/>{root_extra}</Relationships>'
        ),
        main: f'<?xml version="1.0"?><{tag} {declaration}>{body}</{tag}>',
    }
    for name, relationships in (rels or {}).items():
        files[name] = (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{relationships}</Relationships>"
        )
    files.update(parts or {})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


def rel(identifier: str, kind: str, target: str, external: bool = False) -> str:
    mode = ' TargetMode="External"' if external else ""
    return f'<Relationship Id="{identifier}" Type="{R}/{kind}" Target="{target}"{mode}/>'


SLIDE = f"{OD}.presentationml.slide+xml"
SLIDE_NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    f'xmlns:r="{R}" xmlns:q="{R}"'
)


def slide(path: Path, content: str) -> Path:
    return make(
        path, {"ppt/slides/slide1.xml": f'<?xml version="1.0"?><p:sld {SLIDE_NS}>{content}</p:sld>'},
        {"ppt/slides/slide1.xml": SLIDE},
        {"ppt/slides/_rels/slide1.xml.rels": rel("rId9", "hyperlink", "http://canary.example/v.mp4", True)},
    )


# --- controls -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("extension", [".docx", ".xlsx", ".pptx"])
def test_minimal_packages_are_accepted(tmp_path: Path, extension: str) -> None:
    """TEST-VAL-31: the control for everything below."""
    result = validate_file(make(tmp_path / f"min{extension}"))
    assert result.accepted, result.findings


def test_a_real_hyperlink_element_is_accepted(tmp_path: Path) -> None:
    """TEST-VAL-32: the same external hyperlink relationship is fine when a hyperlink element uses it."""
    assert validate_file(slide(tmp_path / "ok.pptx", '<a:hlinkClick r:id="rId9"/>')).accepted


# --- H1: relationship use is decided by namespace, not by spelling --------------------------------------------------

@pytest.mark.parametrize("markup", [
    '<a:videoFile r:link="rId9"/>',
    "<a:videoFile r:link='rId9'/>",
    '<a:videoFile q:link="rId9"/>',
    '<a:videoFile r:link = "rId9"/>',
    '<a:videoFile r:link="rId&#57;"/>',
    '<a:blip r:embed="rId9"/>',
])
def test_a_hyperlink_relationship_used_as_content_is_refused_however_it_is_written(
    tmp_path: Path, markup: str
) -> None:
    """TEST-VAL-33 (review H1)"""
    assert "external_reference" in codes(validate_file(slide(tmp_path / "h.pptx", markup)))


# --- H2: decisions come from relationships and content types, not from file names -----------------------------------

def test_a_decoy_main_part_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-34: the real workbook is named by _rels/.rels, not by the conventional path."""
    path = make(tmp_path / "d.xlsx", {"xl/wb.dat": b"<workbook/>"}, {"xl/wb.dat": f"{OD}.spreadsheetml.sheet.main+xml"})
    swapped = modified(path, tmp_path / "d2.xlsx", replace={"_rels/.rels": (
        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="xl/wb.dat"/></Relationships>'
    )})
    assert "type_mismatch" in codes(validate_file(swapped))


@pytest.mark.parametrize(("name", "kind", "expected"), [
    ("word/a.dat", "application/vnd.ms-office.vbaProject", "macro"),
    ("word/b.dat", f"{OD}.oleObject", "embedded_object"),
    ("word/c.dat", f"{OD}.package", "embedded_object"),
    ("word/d.dat", "application/vnd.ms-office.activeX", "embedded_object"),
    ("word/e.xml", f"{OD}.spreadsheetml.externalLink+xml", "external_data"),
    ("word/f.xml", f"{OD}.spreadsheetml.connections+xml", "external_data"),
    ("word/g.bin", "application/octet-stream", "unsupported_part"),
])
def test_forbidden_parts_are_refused_whatever_they_are_named(
    tmp_path: Path, name: str, kind: str, expected: str
) -> None:
    """TEST-VAL-35 (review H2): the content type decides."""
    path = make(tmp_path / "r.docx", {name: b"<x/>" if name.endswith("xml") else b"x"}, {name: kind})
    assert expected in codes(validate_file(path))


def test_an_unknown_part_without_a_content_type_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-36: default deny."""
    assert "unsupported_part" in codes(validate_file(make(tmp_path / "u.docx", {"word/mystery.zzz": b"x"})))


def test_xml_is_scanned_even_when_the_part_has_an_odd_name(tmp_path: Path) -> None:
    """TEST-VAL-37: a part with an XML content type is parsed whatever its extension."""
    body = '<w:x xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:altChunk/></w:x>'
    path = make(tmp_path / "x.docx", {"word/y.dat": body}, {"word/y.dat": "application/xml"})
    assert "external_reference" in codes(validate_file(path))


def test_formulas_are_found_in_any_part_and_any_formula_element(tmp_path: Path) -> None:
    """TEST-VAL-38: data validation and conditional formats, in a sheet at an unusual path."""
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dataValidations><dataValidation>'
        '<formula1>WEBSERVICE("http://canary.example/x")</formula1></dataValidation></dataValidations></worksheet>'
    )
    path = make(tmp_path / "f.xlsx", {"xl/ws/s.xml": sheet}, {"xl/ws/s.xml": f"{OD}.spreadsheetml.worksheet+xml"})
    assert "external_data" in codes(validate_file(path))


def test_an_unusual_namespace_prefix_does_not_hide_an_element(tmp_path: Path) -> None:
    """TEST-VAL-39: the parser resolves names; a prefix with a hyphen is no help."""
    body = '<w-x:p xmlns:w-x="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w-x:altChunk/></w-x:p>'
    path = make(tmp_path / "p.docx", {"word/z.xml": body}, {"word/z.xml": f"{OD}.wordprocessingml.styles+xml"})
    assert "external_reference" in codes(validate_file(path))


# --- H3: the format is forced -----------------------------------------------------------------------------------------

def test_an_odf_payload_inside_an_ooxml_file_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-40 (review H3)"""
    parts = {"content.xml": "<a/>"}
    path = make(tmp_path / "poly.docx", parts)
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(tmp_path / "poly2.docx", "w") as target:
        target.writestr("mimetype", "application/vnd.oasis.opendocument.presentation", compress_type=zipfile.ZIP_STORED)
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
    assert "type_mismatch" in codes(validate_file(tmp_path / "poly2.docx"))


def test_an_ooxml_marker_inside_an_odf_file_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-41"""
    base = _odf(tmp_path / "a.odt", ODT, "<office:text/>")
    mixed = modified(base, tmp_path / "m.odt", add={"[Content_Types].xml": "<Types/>"})
    assert "type_mismatch" in codes(validate_file(mixed))


def test_a_main_part_with_the_wrong_content_type_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-42"""
    path = make(tmp_path / "w.docx")
    with zipfile.ZipFile(path) as archive:
        types = archive.read("[Content_Types].xml").decode()
    wrong = types.replace("wordprocessingml.document.main+xml", "wordprocessingml.template.main+xml")
    path2 = modified(path, tmp_path / "t.docx", replace={"[Content_Types].xml": wrong})
    assert "type_mismatch" in codes(validate_file(path2))


# --- H4: ODF gaps -----------------------------------------------------------------------------------------------------

def manifest(extra: str) -> str:
    return (
        '<?xml version="1.0"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        f'manifest:version="1.3"><manifest:file-entry manifest:full-path="/" manifest:media-type="{ODT}"/>{extra}'
        "</manifest:manifest>"
    )


def test_odf_encryption_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-43 (review H4): recorded in the manifest, not in the ZIP flags."""
    base = _odf(tmp_path / "e.odt", ODT, "<office:text/>")
    encrypted = manifest('<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml">'
                         '<manifest:encryption-data manifest:checksum-type="x"/></manifest:file-entry>')
    first = modified(base, tmp_path / "e2.odt", replace={"META-INF/manifest.xml": encrypted})
    assert "encrypted" in codes(validate_file(first))
    assert "encrypted" in codes(validate_file(modified(base, tmp_path / "e3.odt", add={"encrypted-package": b"x"})))


def test_nested_sub_documents_and_ole_objects_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-44"""
    base = _odf(tmp_path / "n.odt", ODT, "<office:text/>")
    deep = modified(base, tmp_path / "deep.odt", add={"x/y/content.xml": "<a/>"})
    assert "embedded_object" in codes(validate_file(deep))
    ole = _odf(tmp_path / "ole.odt", ODT, f'<office:text><draw:object-ole {_xlink("Object 1")}/></office:text>')
    assert "embedded_object" in codes(validate_file(ole))


def test_every_xml_entry_of_an_odf_package_is_scanned(tmp_path: Path) -> None:
    """TEST-VAL-45: a script binding in a configuration part, and a form or xforms source that names a host."""
    base = _odf(tmp_path / "c.odt", ODT, "<office:text/>")
    script = (
        '<m:item xmlns:m="urn:x" m:command="vnd.sun.star.script:Standard.Module1.Main?language=Basic'
        '&amp;location=document"/>'
    )
    wired = modified(base, tmp_path / "c2.odt", add={"Configurations2/toolbar/x.xml": script})
    assert "macro" in codes(validate_file(wired))
    form = _odf(tmp_path / "f.odt", ODT, '<office:text><xforms:instance xmlns:xforms="urn:y" src="http://canary.example/x"/></office:text>')
    assert "external_reference" in codes(validate_file(form))


def test_percent_encoded_escapes_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-46 (review L3)"""
    base = _odf(tmp_path / "p.odt", ODT, f'<office:text><draw:image {_xlink("%2e%2e/%2e%2e/x.png")}/></office:text>')
    assert "external_reference" in codes(validate_file(base))


# --- H5: no unbounded work; the validator can run in a limited process ------------------------------------------------

def test_a_part_that_would_make_a_pattern_scan_quadratic_is_handled_quickly(tmp_path: Path) -> None:
    """TEST-VAL-47 (review H5): the old pattern scan was quadratic on this input; the parser rejects it at once."""
    # Incompressible filler keeps the compression-ratio check out of the way, as the reviewer described.
    noise = random.Random(7)  # noqa: S311 - deterministic test data, not a secret
    hostile = b"".join(b"<w:instrText " + noise.randbytes(6).hex().encode() for _ in range(60_000))
    path = make(tmp_path / "re.docx", {"word/q.xml": hostile}, {"word/q.xml": f"{OD}.wordprocessingml.styles+xml"})
    started = time.monotonic()
    result = validate_file(path)
    assert time.monotonic() - started < 20 and "malformed" in codes(result)


def test_isolated_validation_gives_the_same_answer(tmp_path: Path) -> None:
    """TEST-VAL-48"""
    work = ensure_private_directory(tmp_path / "work")
    good, bad = make(tmp_path / "g.docx"), slide(tmp_path / "b.pptx", '<a:videoFile r:link="rId9"/>')
    assert validate_isolated(good, work).accepted
    refused = validate_isolated(bad, work)
    assert "external_reference" in codes(refused) and refused.sha256 == validate_file(bad).sha256


def test_a_check_that_runs_out_of_time_is_a_refusal(tmp_path: Path) -> None:
    """TEST-VAL-49: the application process is not stalled; the answer is never 'accepted'."""
    work = ensure_private_directory(tmp_path / "work")
    result = validate_isolated(make(tmp_path / "g.docx"), work, seconds=0.01)
    assert "too_slow" in codes(result) and not result.accepted


def test_a_missing_file_is_a_refusal_in_the_worker_too(tmp_path: Path) -> None:
    """TEST-VAL-50"""
    work = ensure_private_directory(tmp_path / "work")
    assert not validate_isolated(tmp_path / "absent.docx", work).accepted


# --- M1: damaged input is a rejection, never an exception or a leftover copy -----------------------------------------

def corrupt_deflate(source: Path, target: Path) -> Path:
    raw = bytearray(source.read_bytes())
    with zipfile.ZipFile(source) as archive:
        info = archive.getinfo("word/document.xml")
    start = info.header_offset + 30 + len(info.filename) + 4
    for index in range(start, start + 12):
        raw[index] ^= 0xFF
    target.write_bytes(bytes(raw))
    return target


def test_a_corrupt_compressed_stream_is_refused_and_leaves_no_copy(tmp_path: Path) -> None:
    """TEST-VAL-51 (review M1)"""
    damaged = corrupt_deflate(make(tmp_path / "ok.docx", {"word/pad.xml": "<a/>" * 200}), tmp_path / "bad.docx")
    assert not validate_file(damaged).accepted
    temp_root = ensure_private_directory(tmp_path / "tmp")
    with pytest.raises(DocumentRejected):
        prepare_for_opening(damaged, temp_root, isolated=False)
    with pytest.raises(DocumentRejected):
        prepare_for_opening(damaged, temp_root)
    assert list(temp_root.iterdir()) == []


# --- M3: one unambiguous ZIP layout ----------------------------------------------------------------------------------

def test_zip_layout_differences_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-52 (review M3): comment, leading data, local header that disagrees with the central directory."""
    good = make(tmp_path / "ok.docx")
    assert validate_file(good).accepted
    raw = good.read_bytes()
    (tmp_path / "lead.docx").write_bytes(b"JUNK" * 10 + raw)
    assert not validate_file(tmp_path / "lead.docx").accepted
    end = raw.rindex(b"PK\x05\x06")
    commented = raw[:end + 20] + struct.pack("<H", 5) + b"hello"
    (tmp_path / "comment.docx").write_bytes(commented)
    assert "malformed" in codes(validate_file(tmp_path / "comment.docx"))
    changed = bytearray(raw)
    changed[30:30 + len("[Content_Types].xml")] = b"[Content_Types].xmX"
    (tmp_path / "name.docx").write_bytes(bytes(changed))
    assert "malformed" in codes(validate_file(tmp_path / "name.docx"))


def test_a_non_ascii_name_without_the_unicode_flag_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-53: other readers may decode the name differently."""
    path = make(tmp_path / "n.docx")
    raw = bytearray(path.read_bytes())
    marker = b"word/document.xml"
    for signature in (b"PK\x03\x04", b"PK\x01\x02"):
        offset = 30 if signature == b"PK\x03\x04" else 46
        position = 0
        while (position := raw.find(signature, position)) != -1:
            if raw[position + offset:position + offset + len(marker)] == marker:
                raw[position + offset + 5] = 0xE9
            position += 4
    path.write_bytes(bytes(raw))
    assert "unsafe_name" in codes(validate_file(path))


# --- M4: encodings and markup tricks -------------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    '<w:p><w:r><w:instrText><![CDATA[INCLUDEPICTURE "http://canary.example/x.png"]]></w:instrText></w:r></w:p>',
    '<w:p><w:r><w:instrText>INCLUDE&#x50;ICTURE "http://canary.example/x.png"</w:instrText></w:r></w:p>',
    "<w:fldSimple w:instr='INCLUDETEXT \"http://canary.example/x.docx\"'/>",
])
def test_markup_tricks_do_not_hide_a_field(tmp_path: Path, payload: str) -> None:
    """TEST-VAL-54 (review M4): the parser decodes CDATA, character references and single quotes."""
    body = f'<w:body xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{payload}</w:body>'
    path = make(tmp_path / "m.docx")
    changed = modified(path, tmp_path / "m2.docx", replace={"word/document.xml": body})
    assert "external_reference" in codes(validate_file(changed))


def test_a_declared_foreign_encoding_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-55"""
    path = make(tmp_path / "e.docx")
    declared = '<?xml version="1.0" encoding="IBM037"?><a/>'
    changed = modified(path, tmp_path / "e2.docx", replace={"word/document.xml": declared})
    assert "xml_encoding" in codes(validate_file(changed))
    utf8 = '<?xml version="1.0" encoding="UTF-8"?><a/>'
    ok = modified(path, tmp_path / "e3.docx", replace={"word/document.xml": utf8})
    assert "xml_encoding" not in codes(validate_file(ok))


def test_ods_controls_still_pass_the_parser_based_scan(tmp_path: Path) -> None:
    """TEST-VAL-56: a plain spreadsheet with a formula and a safe hyperlink is accepted."""
    path = _odf(tmp_path / "s.ods", ODS, (
        '<office:spreadsheet><table:table table:name="S"><table:table-row>'
        '<table:table-cell table:formula="of:=SUM([.B1:.B2])"/>'
        f'<table:table-cell><text:p><text:a {_xlink("https://example.org/")}>x</text:a></text:p></table:table-cell>'
        "</table:table-row></table:table></office:spreadsheet>"
    ))
    assert validate_file(path).accepted, validate_file(path).findings


def test_limits_are_applied_per_call(tmp_path: Path) -> None:
    """TEST-VAL-57"""
    big: dict[str, Any] = {"word/pad.xml": "<a>" + "x" * 5000 + "</a>"}
    path = make(tmp_path / "b.docx", big)
    assert "part_too_large" in codes(validate_file(path, Limits(inspected_part_bytes=1000)))


@pytest.mark.parametrize("target", [
    "%255c%255ccanary.lab.test%255cshare", "%252F%252Fcanary.lab.test/file", "%2568ttp%253A//canary.lab.test",
    "  file://canary.lab.test/share", "http&#x9;://canary.lab.test",
])
def test_ambiguous_internal_targets_are_rejected(tmp_path: Path, target: str) -> None:
    path = make(tmp_path / "picture.docx", rels={"word/_rels/document.xml.rels": rel("img", "image", target)})
    assert "external_reference" in codes(validate_file(path))


@pytest.mark.parametrize("formula", [
    "HYPERLINK(A1)", 'HYPERLINK ("https://example.org/"&amp;A1,"label")',
    'HYPERLINK(CHAR(92)&amp;CHAR(92)&amp;A1)', 'HYPERLINK("smb://canary.lab.test/share")',
])
def test_computed_or_share_hyperlink_is_not_a_literal_web_link(tmp_path: Path, formula: str) -> None:
    path = make(tmp_path / "book.xlsx", {"xl/item.xml": f"<worksheet><f>{formula}</f></worksheet>"})
    assert "unsafe_hyperlink" in codes(validate_file(path))


def test_duplicate_relationship_cannot_change_external_link_usage(tmp_path: Path) -> None:
    links = rel("r1", "hyperlink", "https://canary.lab.test/", True) + rel("r1", "image", "image.png")
    path = make(tmp_path / "link.docx", rels={"word/_rels/document.xml.rels": links})
    assert "external_reference" in codes(validate_file(path))


@pytest.mark.parametrize("action", ["ppaction://program", "ppaction://macro", "ppaction://hlinkfile"])
def test_slide_actions_cannot_launch_external_resources(tmp_path: Path, action: str) -> None:
    path = make(tmp_path / "slide.pptx", {"ppt/slide.xml": f'<hlinkClick action="{action}"/>'})
    assert "unsafe_hyperlink" in codes(validate_file(path))


@pytest.mark.parametrize("formula", ["_xlfn.IMAGE(A1)", "STOCKHISTORY(A2, B2)"])
def test_remote_functions_cannot_hide_the_destination_in_a_cell(tmp_path: Path, formula: str) -> None:
    path = make(tmp_path / "book.xlsx", {"xl/item.xml": f"<worksheet><f>{formula}</f></worksheet>"})
    assert "external_data" in codes(validate_file(path))
