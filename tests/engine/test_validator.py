"""The structural document validator (ADR 0003 layers 1 to 4), with real LibreOffice-written files and hostile fixtures.

Every hostile case is paired with legitimate documents that must be ACCEPTED, so that a validator that rejects
everything cannot pass. A passing validator is one layer, not a security boundary.
"""

import hashlib
import io
import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest
from link_fixtures import FIXTURES, _odf, _xlink
from pptx import Presentation
from test_engine_real import ENGINE, HINDI, create, fixture

from core.private_dirs import ensure_private_directory
from engine.profile import SETTINGS
from engine.validator import (
    DocumentRejected,
    Limits,
    prepare_for_opening,
    validate_file,
    validate_stream,
)

needs_engine = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
ODT = "application/vnd.oasis.opendocument.text"
ODS = "application/vnd.oasis.opendocument.spreadsheet"


def codes(result: Any) -> set[str]:
    return {finding.code for finding in result.findings}


def package(path: Path, parts: dict[str, bytes | str], stored_first: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        if stored_first:
            archive.writestr("mimetype", stored_first, compress_type=zipfile.ZIP_STORED)
        for name, data in parts.items():
            archive.writestr(name, data)
    return path


def modified(source: Path, target: Path, add: dict[str, bytes | str] | None = None,
             replace: dict[str, bytes | str] | None = None) -> Path:
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            data = (replace or {}).get(item.filename, old.read(item.filename))
            new.writestr(item, data)
        for name, data in (add or {}).items():
            new.writestr(name, data)
    return target


# --- legitimate documents are accepted -------------------------------------------------------------------------------

def make_clean_ooxml(folder: Path) -> dict[str, Path]:
    document = docx.Document()
    document.add_paragraph(HINDI)
    document.add_paragraph("see ")
    part = document.part
    relationship = part.relate_to("https://example.org/page", "http://schemas.openxmlformats.org/officeDocument/2006/"
                                  "relationships/hyperlink", is_external=True)
    assert relationship
    document.save(str(folder / "clean.docx"))
    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    sheet["A1"], sheet["A2"], sheet["B1"] = 2, "=SUM(A1:A1)*7", HINDI
    sheet["A3"] = '=HYPERLINK("https://example.org","site")'
    book.save(folder / "clean.xlsx")
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = HINDI  # type: ignore[union-attr]
    deck.save(str(folder / "clean.pptx"))
    return {name: folder / name for name in ("clean.docx", "clean.xlsx", "clean.pptx")}


def test_clean_python_generated_documents_are_accepted(tmp_path: Path) -> None:
    """TEST-VAL-01"""
    for name, path in make_clean_ooxml(tmp_path).items():
        result = validate_file(path)
        assert result.accepted, (name, result.findings)
        assert result.kind == "ooxml" and len(result.sha256) == 64


@needs_engine
@pytest.mark.parametrize("kind", ["writer", "sheets", "slides"])
def test_documents_written_by_the_real_engine_are_accepted(tmp_path: Path, kind: str) -> None:
    """TEST-VAL-02: the product's own blank documents (DOCX, XLSX, PPTX) are not falsely rejected."""
    output, _ = create(kind, ensure_private_directory(tmp_path / "w"))
    result = validate_file(output)
    assert result.accepted, result.findings


@needs_engine
def test_real_libreoffice_odf_documents_are_accepted(tmp_path: Path) -> None:
    """TEST-VAL-03"""
    work = ensure_private_directory(tmp_path / "odf")
    fixture(work, "make_odf_documents", SETTINGS, folder=str(work), text=HINDI)
    for name in ("real.odt", "real.ods", "real.odp"):
        result = validate_file(work / name)
        assert result.accepted, (name, result.findings)
        assert result.kind == "odf"


# --- every hostile fixture is rejected, with a plain reason ---------------------------------------------------

@pytest.mark.parametrize("name", list(FIXTURES))
def test_every_external_content_fixture_is_rejected(tmp_path: Path, name: str) -> None:
    """TEST-VAL-04: all 16 fixtures that the network tests use, including linked video."""
    document = FIXTURES[name][1](ensure_private_directory(tmp_path / "f"), "http://192.0.2.1:9/x")
    result = validate_file(document)
    assert not result.accepted, f"{name} passed the validator: it must be refused"
    assert result.reasons() and all(reason.endswith(".") for reason in result.reasons())
    assert codes(result) & {"external_reference", "external_data", "embedded_object", "macro"}, result.findings


def test_a_hyperlink_is_allowed_but_not_a_network_share_or_local_file(tmp_path: Path) -> None:
    """TEST-VAL-05"""
    document = docx.Document()
    document.add_paragraph("x")
    kind = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
    for target in ("\\\\server\\share\\x", "file:///C:/Windows/win.ini", "ms-excel:ofe|u|http://e/x.xlsx"):
        probe = docx.Document()
        probe.part.relate_to(target, kind, is_external=True)
        path = tmp_path / f"link-{secrets.token_hex(3)}.docx"
        probe.save(str(path))
        assert "unsafe_hyperlink" in codes(validate_file(path)), target


def test_a_hyperlink_relationship_used_as_an_image_link_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-06: the relationship type alone is not trusted; how the part uses it is checked."""
    probe = docx.Document()
    rid = probe.part.relate_to("https://example.org/p.png", "http://schemas.openxmlformats.org/officeDocument/2006/"
                               "relationships/hyperlink", is_external=True)
    probe.save(str(tmp_path / "h.docx"))
    with zipfile.ZipFile(tmp_path / "h.docx") as archive:
        body = archive.read("word/document.xml").decode()
    picture = (
        '<w:p><w:r><w:pict xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'xmlns:v="urn:schemas-microsoft-com:vml"><v:imagedata r:link="{rid}"/></w:pict></w:r></w:p>'
    )
    changed = body.replace("</w:body>", picture + "</w:body>")
    path = modified(tmp_path / "h.docx", tmp_path / "used.docx", replace={"word/document.xml": changed})
    assert "external_reference" in codes(validate_file(path))


@pytest.mark.parametrize("instruction", ["INCLUDEPICTURE", "INCLUDETEXT", "DDEAUTO", "LINK"])
def test_word_fields_that_fetch_are_refused_even_when_split_over_runs(tmp_path: Path, instruction: str) -> None:
    """TEST-VAL-07"""
    probe = docx.Document()
    probe.add_paragraph("x")
    probe.save(str(tmp_path / "f.docx"))
    with zipfile.ZipFile(tmp_path / "f.docx") as archive:
        body = archive.read("word/document.xml").decode()
    half = len(instruction) // 2
    runs = "".join(f"<w:r><w:instrText>{part}</w:instrText></w:r>" for part in (instruction[:half], instruction[half:]))
    path = modified(tmp_path / "f.docx", tmp_path / "split.docx",
                    replace={"word/document.xml": body.replace("</w:body>", f"<w:p>{runs}</w:p></w:body>")})
    assert "external_reference" in codes(validate_file(path))


@pytest.mark.parametrize("formula", ["WEBSERVICE(\"http://e/x\")", "RTD(\"a\",,\"b\")", "DDE(\"a\";\"b\";\"c\")",
                                     "'\\\\server\\share\\[x.xlsx]S'!A1", "FILTERXML(\"a\",\"b\")"])
def test_formulas_that_reach_outside_are_refused(tmp_path: Path, formula: str) -> None:
    """TEST-VAL-08"""
    book = openpyxl.Workbook()
    book.worksheets[0]["A1"] = "=" + formula
    book.save(tmp_path / "f.xlsx")
    assert "external_data" in codes(validate_file(tmp_path / "f.xlsx"))


# --- macros and embedded objects -------------------------------------------------------------------------------------

@pytest.mark.parametrize("part", ["word/vbaProject.bin", "word/vbaData.xml", "xl/macrosheets/sheet1.xml"])
def test_macro_parts_are_refused(tmp_path: Path, part: str) -> None:
    """TEST-VAL-09"""
    source = make_clean_ooxml(tmp_path)["clean.docx"]
    assert "macro" in codes(validate_file(modified(source, tmp_path / "m.docx", add={part: b"x"})))


def test_macro_enabled_content_type_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-10"""
    source = make_clean_ooxml(tmp_path)["clean.docx"]
    with zipfile.ZipFile(source) as archive:
        types = archive.read("[Content_Types].xml").decode()
    changed = types.replace("document.main+xml", "document.macroEnabled.main+xml")
    path = modified(source, tmp_path / "m.docx", replace={"[Content_Types].xml": changed})
    assert "macro" in codes(validate_file(path))


@needs_engine
def test_a_real_libreoffice_macro_document_is_refused(tmp_path: Path) -> None:
    """TEST-VAL-11: made by LibreOffice itself, with an on-load Basic macro (Basic/ and event bindings)."""
    work = ensure_private_directory(tmp_path / "macro")
    from test_engine_real import PERMISSIVE

    fixture(work, "make_macro_document", PERMISSIVE, path=str(work / "m.odt"), marker_url=(work / "x.txt").as_uri(),
            events=["OnLoad"])
    result = validate_file(work / "m.odt")
    assert "macro" in codes(result), result.findings


@pytest.mark.parametrize("part", ["word/embeddings/oleObject1.bin", "word/activeX/activeX1.xml",
                                  "word/embeddings/inner.docx"])
def test_embedded_objects_and_controls_are_refused(tmp_path: Path, part: str) -> None:
    """TEST-VAL-12"""
    source = make_clean_ooxml(tmp_path)["clean.docx"]
    assert "embedded_object" in codes(validate_file(modified(source, tmp_path / "e.docx", add={part: b"x"})))


def test_odf_scripts_event_listeners_and_subdocuments_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-13"""
    listener = ('<office:text xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"/>')
    body = '<office:text><text:p>x</text:p></office:text>'
    base = _odf(tmp_path / "a.odt", ODT, body)
    assert validate_file(base).accepted, validate_file(base).findings
    full = _odf(tmp_path / "s.odt", ODT, "<office:scripts><office:script/></office:scripts><office:text/>")
    assert "macro" in codes(validate_file(full))
    assert "macro" in codes(validate_file(modified(base, tmp_path / "b.odt", add={"Basic/script-lc.xml": "x"})))
    assert "macro" in codes(validate_file(modified(base, tmp_path / "c.odt", add={"Scripts/python/x.py": "x"})))
    nested = modified(base, tmp_path / "d.odt", add={"Object 1/content.xml": listener})
    assert "embedded_object" in codes(validate_file(nested))


# --- ODF references --------------------------------------------------------------------------------------------------

def odf_with_image(tmp_path: Path, href: str, present: bool) -> Path:
    path = _odf(tmp_path / f"i-{secrets.token_hex(3)}.odt", ODT, (
        '<office:text><text:p><draw:frame svg:width="1cm" svg:height="1cm">'
        f'<draw:image {_xlink(href)}/></draw:frame></text:p></office:text>'))
    if not present:
        return path
    return modified(path, tmp_path / f"p-{secrets.token_hex(3)}.odt", add={"Pictures/x.png": b"png"})


def test_odf_images_must_be_inside_the_package(tmp_path: Path) -> None:
    """TEST-VAL-14: a relative name that is not in the package would be read from the file system."""
    assert validate_file(odf_with_image(tmp_path, "Pictures/x.png", True)).accepted
    for href in ("Pictures/x.png", "pic.png", "../pic.png", "C:/pic.png", "\\\\h\\s\\p.png", "http://e/p.png",
                 "file:///C:/p.png"):
        present = href == "Pictures/x.png"
        if present:
            continue
        assert "external_reference" in codes(validate_file(odf_with_image(tmp_path, href, False))), href


def test_odf_hyperlinks_follow_the_same_scheme_rule(tmp_path: Path) -> None:
    """TEST-VAL-15"""
    def doc(href: str) -> Path:
        return _odf(tmp_path / f"h-{secrets.token_hex(3)}.odt", ODT, (
            f'<office:text><text:p><text:a {_xlink(href)}>go</text:a></text:p></office:text>'))
    assert validate_file(doc("https://example.org/")).accepted
    assert validate_file(doc("#Heading1")).accepted
    for href in ("\\\\server\\share", "file:///C:/x", "smb://h/s"):
        assert "unsafe_hyperlink" in codes(validate_file(doc(href))), href


def test_odf_formulas_that_reach_outside_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-16"""
    def sheet(formula: str) -> Path:
        return _odf(tmp_path / f"s-{secrets.token_hex(3)}.ods", ODS, (
            '<office:spreadsheet><table:table table:name="S"><table:table-row><table:table-cell '
            f'table:formula="{formula}"/></table:table-row></table:table></office:spreadsheet>'))
    assert validate_file(sheet("of:=SUM([.B1:.B2])")).accepted
    for formula in ("of:=COM.MICROSOFT.WEBSERVICE(&quot;http://e/x&quot;)", "of:=['file:///C:/x.ods'#$S.A1]"):
        assert "external_data" in codes(validate_file(sheet(formula))), formula


# --- archive and size bounds -----------------------------------------------------------------------------------------

def test_a_decompression_bomb_is_refused_before_it_is_expanded(tmp_path: Path) -> None:
    """TEST-VAL-17: 40 MB of zeros compress to a few KB. Small limits keep the test fast."""
    path = package(tmp_path / "bomb.docx", {"[Content_Types].xml": "<x/>", "word/document.xml": bytes(40 * 2**20)})
    result = validate_file(path, Limits(compression_ratio=50))
    assert "compression_ratio" in codes(result)
    path2 = package(tmp_path / "big.docx", {"[Content_Types].xml": "<x/>", "word/document.xml": bytes(5 * 2**20)})
    assert "expansion_limit" in codes(validate_file(path2, Limits(entry_bytes=2**20, compression_ratio=10**6)))
    total = Limits(total_uncompressed_bytes=2**20, compression_ratio=10**6)
    assert "expansion_limit" in codes(validate_file(path2, total))


def test_too_many_entries_oversized_files_and_nesting_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-18"""
    many = package(tmp_path / "many.docx", {f"p{i}.xml": "<a/>" for i in range(30)})
    assert codes(validate_file(many, Limits(entries=10))) == {"too_many_entries"}
    assert codes(validate_file(many, Limits(file_bytes=100))) == {"too_large"}
    deep = "<a>" * 300 + "</a>" * 300
    path = _odf(tmp_path / "deep.odt", ODT, f"<office:text>{deep}</office:text>")
    assert "xml_too_deep" in codes(validate_file(path))


@pytest.mark.parametrize("name", ["../evil.xml", "/abs.xml", "C:/x.xml", "a\\b.xml", "a/./b.xml", "x\x00y.xml"])
def test_unsafe_entry_names_are_refused(tmp_path: Path, name: str) -> None:
    """TEST-VAL-19"""
    path = tmp_path / "n.docx"
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("placeholder")
        info.filename = name
        archive.writestr(info, b"x")
    assert "unsafe_name" in codes(validate_file(path))


def test_duplicate_and_case_colliding_names_and_encryption_are_refused(tmp_path: Path) -> None:
    """TEST-VAL-20"""
    path = tmp_path / "d.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", b"<a/>")
        archive.writestr("WORD/Document.xml", b"<a/>")
    assert "duplicate_name" in codes(validate_file(path))
    encrypted = tmp_path / "e.docx"
    with zipfile.ZipFile(encrypted, "w") as archive:
        archive.writestr("word/document.xml", b"x")
    raw = bytearray(encrypted.read_bytes())
    for signature, offset in ((b"PK", 6), (b"PK", 8)):
        raw[raw.index(signature) + offset] |= 0x1  # the encryption flag, as a real encrypted file has it
    encrypted.write_bytes(bytes(raw))
    assert "encrypted" in codes(validate_file(encrypted))


@pytest.mark.parametrize(("label", "payload", "expected"), [
    ("doctype", b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>', "xml_entities"),
    ("entity-only", b'<!ENTITY e SYSTEM "file:///C:/Windows/win.ini"><a/>', "xml_entities"),
    ("utf16", "<a/>".encode("utf-16"), "xml_encoding"),
])
def test_xml_entity_declarations_and_odd_encodings_are_refused(
    tmp_path: Path, label: str, payload: bytes, expected: str
) -> None:
    """TEST-VAL-21: no parser ever sees a DTD."""
    source = make_clean_ooxml(tmp_path)["clean.docx"]
    path = modified(source, tmp_path / f"{label}.docx", replace={"word/document.xml": payload})
    assert expected in codes(validate_file(path))


def test_wrong_formats_are_refused_with_reasons(tmp_path: Path) -> None:
    """TEST-VAL-22"""
    clean = make_clean_ooxml(tmp_path)
    (tmp_path / "x.xlsx").write_bytes(clean["clean.docx"].read_bytes())
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0" + bytes(100))
    (tmp_path / "ole.docx").write_bytes(b"\xd0\xcf\x11\xe0" + bytes(100))
    (tmp_path / "text.docx").write_bytes(b"not a zip at all")
    (tmp_path / "doc.pdf").write_bytes(b"%PDF-1.7")
    (tmp_path / "cut.docx").write_bytes(clean["clean.docx"].read_bytes()[:200])
    assert "type_mismatch" in codes(validate_file(tmp_path / "x.xlsx"))
    assert codes(validate_file(tmp_path / "old.doc")) == {"legacy_format"}
    assert codes(validate_file(tmp_path / "ole.docx")) == {"legacy_format"}
    assert codes(validate_file(tmp_path / "text.docx")) == {"not_a_package"}
    assert codes(validate_file(tmp_path / "doc.pdf")) == {"unsupported_extension"}
    assert codes(validate_file(tmp_path / "cut.docx")) & {"malformed", "not_a_package"}
    assert codes(validate_file(tmp_path / "absent.docx")) == {"malformed"}
    odf = package(tmp_path / "late.odt", {"content.xml": "<a/>", "mimetype": ODT})
    assert "malformed" in codes(validate_file(odf))
    wrong = package(tmp_path / "wrongtype.odt", {"content.xml": "<a/>"}, stored_first="application/zip")
    assert "type_mismatch" in codes(validate_file(wrong))


def test_findings_never_carry_document_text_or_paths(tmp_path: Path) -> None:
    """TEST-VAL-23: reasons shown to the user are fixed sentences."""
    marker = "TOP-SECRET-CLIENT-NAME"
    path = _odf(tmp_path / f"{marker}.odt", ODT, f'<office:text><text:p><text:a {_xlink("file:///C:/" + marker)}>'
                                                 "x</text:a></text:p></office:text>")
    result = validate_file(path)
    text = repr(result.findings) + " ".join(result.reasons())
    assert result.findings and marker not in text and str(tmp_path) not in text


# --- original preserved, safe temporary storage ----------------------------------------------------------------------

def test_the_original_is_never_changed_and_the_copy_is_private_and_removed(tmp_path: Path) -> None:
    """TEST-VAL-24"""
    source = make_clean_ooxml(tmp_path)["clean.docx"]
    before = (hashlib.sha256(source.read_bytes()).hexdigest(), source.stat().st_mtime_ns, source.stat().st_size)
    temp_root = ensure_private_directory(tmp_path / "tmp")
    prepared = prepare_for_opening(source, temp_root)
    assert prepared.copy != source and prepared.copy.read_bytes() == source.read_bytes()
    assert prepared.copy.parent.parent == temp_root and prepared.sha256 == before[0]
    after = (hashlib.sha256(source.read_bytes()).hexdigest(), source.stat().st_mtime_ns, source.stat().st_size)
    assert after == before
    # A rejection leaves nothing behind in the private temporary folder.
    hostile = FIXTURES["pptx-image"][1](ensure_private_directory(tmp_path / "h"), "http://192.0.2.1:9/x")
    folders = set(temp_root.iterdir())
    with pytest.raises(DocumentRejected) as rejected:
        prepare_for_opening(hostile, temp_root)
    assert rejected.value.result.reasons() and set(temp_root.iterdir()) == folders


def test_the_copy_is_bounded_while_it_is_made(tmp_path: Path) -> None:
    """TEST-VAL-25: a file that grows or lies about its size cannot fill the disk."""
    big = tmp_path / "big.docx"
    big.write_bytes(b"PK\x03\x04" + bytes(3 * 2**20))
    temp_root = ensure_private_directory(tmp_path / "tmp")
    with pytest.raises(DocumentRejected) as rejected:
        prepare_for_opening(big, temp_root, Limits(file_bytes=2**20))
    assert codes(rejected.value.result) == {"too_large"} and list(temp_root.iterdir()) == []


def test_validation_of_a_stream_needs_no_file_system(tmp_path: Path) -> None:
    """TEST-VAL-26"""
    source = make_clean_ooxml(tmp_path)["clean.xlsx"]
    assert validate_stream(io.BytesIO(source.read_bytes()), ".xlsx").accepted


def test_a_document_that_is_slow_to_check_does_not_block_forever(tmp_path: Path) -> None:
    """TEST-VAL-27: wide XML is walked in bounded time (a coarse bound: 100k elements)."""
    body = "<office:text>" + "<text:p>x</text:p>" * 100_000 + "</office:text>"
    path = _odf(tmp_path / "wide.odt", ODT, body)
    started = time.monotonic()
    result: list[Any] = []
    worker = threading.Thread(target=lambda: result.append(validate_file(path)))
    worker.start()
    worker.join(timeout=60)
    assert not worker.is_alive() and result[0].accepted and time.monotonic() - started < 60
