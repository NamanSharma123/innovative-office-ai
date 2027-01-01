"""Structural validation of an existing document before any LibreOffice process sees it (ADR 0003, layers 1 to 4).

This is ONE security layer. It is not a sandbox and not a network control: a document can pass it and still exploit
a parser flaw, and references built by formulas at run time cannot be found by structure. The network and process
controls are separate requirements. A rejection is an explanation to the user, never a silent change: documents are
never repaired or stripped, and the original file is only read.

Design (after internal review 3, findings H1 to H5):
- Default deny. Every package part must have a known content type; XML parts are parsed with a real parser (never
  searched with patterns), attributes are resolved by namespace URI, not by prefix, and every part that has an XML
  content type is parsed whatever its file name is.
- OOXML is walked through its relationships and content types: the main part must be the one `_rels/.rels` names and
  must have the content type that matches the extension. ODF is walked through its manifest.
- The format is forced: a package that carries markers of the other family is refused.
- The ZIP layout must be unambiguous (one local header per entry, contiguous, no comment, names agree), so that other
  readers see the same entries.
- Run it through `validate_isolated`, which uses a separate process with memory and time limits.

Standard library only. Formats: DOCX, XLSX, PPTX, ODT, ODS, ODP. Everything else is refused with a reason.
"""

import hashlib
import io
import posixpath
import re
import secrets
import shutil
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from html import unescape as html_unescape
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import unquote
from xml.etree import ElementTree as ET


@dataclass(frozen=True)
class Limits:
    """Initial values, to be tuned with measured legitimate documents (ADR 0003)."""

    file_bytes: int = 100 * 1024 * 1024
    entries: int = 5000
    total_uncompressed_bytes: int = 500 * 1024 * 1024
    entry_bytes: int = 200 * 1024 * 1024
    compression_ratio: int = 200
    # Parts read into memory for parsing. A larger XML part is refused as not inspectable.
    inspected_part_bytes: int = 32 * 1024 * 1024
    xml_depth: int = 256
    name_length: int = 260


DEFAULT_LIMITS = Limits()
EXTENSION_KIND = {
    ".docx": ("ooxml", "word/document.xml"), ".xlsx": ("ooxml", "xl/workbook.xml"),
    ".pptx": ("ooxml", "ppt/presentation.xml"),
    # Macro-enabled formats (addendum 001): recognised, and only accepted when the caller allows macro-bearing files.
    ".docm": ("ooxml", "word/document.xml"), ".xlsm": ("ooxml", "xl/workbook.xml"),
    ".pptm": ("ooxml", "ppt/presentation.xml"),
    ".odt": ("odf", "application/vnd.oasis.opendocument.text"),
    ".ods": ("odf", "application/vnd.oasis.opendocument.spreadsheet"),
    ".odp": ("odf", "application/vnd.oasis.opendocument.presentation"),
}
_MAIN_CONTENT_TYPE = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
}
_MACRO_EXTENSIONS = frozenset({".docm", ".xlsm", ".pptm"})
_MACRO_MAIN_TYPE = {
    ".docm": "application/vnd.ms-word.document.macroenabled.main+xml",
    ".xlsm": "application/vnd.ms-excel.sheet.macroenabled.main+xml",
    ".pptm": "application/vnd.ms-powerpoint.presentation.macroenabled.main+xml",
}
VALIDATION_SECONDS = 60
VALIDATION_MEMORY_BYTES = 1024 * 1024 * 1024

_EXPLANATIONS = {
    "unsupported_extension": "This file type is not supported for opening yet.",
    "legacy_format": "Older binary Office formats cannot be checked for safety and are not supported yet.",
    "not_a_package": "The file is not a valid Office document package.",
    "type_mismatch": "The file's contents do not match its extension.",
    "too_large": "The file is larger than the allowed size.",
    "too_many_entries": "The document contains an unusually large number of internal files.",
    "expansion_limit": "The document would expand to an unsafe size when opened.",
    "compression_ratio": "A part of the document is compressed in a way typical of decompression bombs.",
    "encrypted": "Encrypted or password-protected documents cannot be checked for safety.",
    "unsafe_name": "The document contains an internal file with an unsafe name or path.",
    "duplicate_name": "The document contains duplicate internal file names.",
    "malformed": "The document is damaged or malformed.",
    "xml_entities": "The document uses XML declarations that are not allowed for safety.",
    "xml_encoding": "The document uses an XML encoding that cannot be checked for safety.",
    "xml_too_deep": "The document has an unsafe XML structure.",
    "part_too_large": "A part of the document is too large to check for safety.",
    "too_slow": "The document took too long to check for safety.",
    "unsupported_part": "The document contains parts of a type that cannot be checked for safety.",
    "macro": "The document contains macros or scripts. Macros are not allowed.",
    "embedded_object": "The document contains embedded objects or controls that cannot be checked for safety.",
    "external_reference": "The document links to content outside the file (a web address, network share, "
                          "local file, template or media). Linked content is not allowed.",
    "external_data": "The document uses external data connections, links or web functions.",
    "unsafe_hyperlink": "The document contains a link to a network share, local file or unusual address.",
}


@dataclass(frozen=True)
class Finding:
    code: str
    part: str = ""
    detail: str = ""  # short, fixed vocabulary; never document text or a user path


@dataclass
class _Macros:
    """What a macro-bearing document carries. Only containers are described; macro code is never parsed or run."""

    parts: list[dict[str, Any]] = field(default_factory=list)
    events: int = 0
    signed: bool = False
    targets: set[str] = field(default_factory=set)
    bindings: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, name: str, kind: str, data: bytes) -> None:
        self.parts.append({"name": name, "kind": kind, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    def to_dict(self) -> dict[str, Any]:
        return {
            "bearing": bool(self.parts or self.events), "parts": sorted(self.parts, key=lambda part: part["name"]),
            "events": self.events, "signed": self.signed, "bindings": sorted(self.bindings),
        }


@dataclass
class Result:
    kind: str = ""
    sha256: str = ""
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    macros: dict[str, Any] = field(default_factory=dict)  # filled only when macro-bearing files are allowed

    @property
    def accepted(self) -> bool:
        return not self.findings

    def reasons(self) -> list[str]:
        """Plain-language, de-duplicated explanations for the user."""
        seen: list[str] = []
        for finding in self.findings:
            text = _EXPLANATIONS.get(finding.code, "The document cannot be checked for safety.")
            if text not in seen:
                seen.append(text)
        return seen

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "sha256": self.sha256, "stats": self.stats, "macros": self.macros,
            "findings": [[f.code, f.part, f.detail] for f in self.findings],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Result:
        return cls(
            kind=str(data.get("kind", "")), sha256=str(data.get("sha256", "")),
            findings=[Finding(str(a), str(b), str(c)) for a, b, c in data.get("findings", [])],
            stats={str(k): int(v) for k, v in dict(data.get("stats", {})).items()},
            macros=dict(data.get("macros", {})),
        )


class DocumentRejected(Exception):
    def __init__(self, result: Result) -> None:
        super().__init__("document_rejected")
        self.result = result


# --- constants for the scans ------------------------------------------------------------------------------------------

_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_XML_DECLARATION = re.compile(rb"\s{0,16}<\?xml[^>]{0,300}?encoding\s*=\s*[\"']([^\"']{1,40})")
_SAFE_HYPERLINK = re.compile(r"^(https?://|mailto:)", re.IGNORECASE)
_HAS_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FORMULA_EXTERNAL = re.compile(
    r"(WEBSERVICE|\b(?:IMAGE|STOCKHISTORY)\s*\(|"
    r"\bRTD\s*\(|\bDDE\s*\(|\bDDEAUTO|FILTERXML\s*\(|://|\\\\|'file:|\bfile:)", re.IGNORECASE
)
_FIELD_EXTERNAL = re.compile(r"\b(INCLUDEPICTURE|INCLUDETEXT|LINK|DDEAUTO|DDE|IMPORT|AUTOTEXT)\b", re.IGNORECASE)
_SCRIPT_URL = re.compile(r"^\s*(vnd\.sun\.star\.script:|macro:|javascript:|vbscript:)", re.IGNORECASE)

_R_NAMESPACES = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://purl.oclc.org/ooxml/officeDocument/relationships",
)
_URL_ATTRIBUTES = frozenset({"href", "src", "action", "url", "image-data", "data"})
_LOCAL_SLIDE_ACTION = re.compile(
    r"ppaction://(?:hlinksldjump|hlinkshowjump\?jump=(?:firstslide|lastslide|nextslide|previousslide|endshow)|media)",
    re.IGNORECASE,
)
_HYPERLINK_ELEMENTS = frozenset({"hyperlink", "hlinkClick", "hlinkHover", "hlinkMouseOver"})
_OOXML_ELEMENTS = {
    "altChunk": "external_reference", "attachedTemplate": "external_reference", "subDoc": "external_reference",
    "externalReference": "external_data", "externalData": "external_data", "ddeLink": "external_data",
    "oleLink": "external_data", "webPr": "external_data", "dbPr": "external_data", "queryTable": "external_data",
    "oleObj": "embedded_object", "OLEObject": "embedded_object", "control": "embedded_object",
}
_FORMULA_ELEMENTS = frozenset({
    "f", "formula", "formula1", "formula2", "definedName", "calculatedColumnFormula", "totalsRowFormula",
})
_CONTENT_TYPE_DENY = (
    ("vbaproject", "macro"), ("macroenabled", "macro"), ("macrosheet", "macro"), ("oleobject", "embedded_object"),
    ("activex", "embedded_object"), ("openxmlformats-officedocument.package", "embedded_object"),
    ("externallink", "external_data"), ("connections", "external_data"), ("querytable", "external_data"),
    ("webextension", "external_data"),
)
# Matched on the LAST path segment of the relationship type (".../relationships/package" is an embedded package,
# while ".../package/2006/relationships/metadata/core-properties" is ordinary metadata).
_RELATIONSHIP_DENY = (
    ("vbaproject", "macro"), ("oleobject", "embedded_object"), ("package", "embedded_object"),
    ("control", "embedded_object"), ("activex", "embedded_object"), ("externallink", "external_data"),
    ("connections", "external_data"), ("querytable", "external_data"), ("attachedtemplate", "external_reference"),
    ("subdocument", "external_reference"), ("afchunk", "external_reference"), ("frame", "external_reference"),
    ("webextension", "external_data"),
)
_LO_BASIC_DOCTYPE = re.compile(
    rb'<!DOCTYPE [\w:]+ PUBLIC "-//OpenOffice\.org//DTD OfficeDocument 1\.0//EN" "[\w.]+\.dtd">'
)
_VBA_TYPES = frozenset({
    "application/vnd.ms-office.vbaproject", "application/vnd.ms-office.vbaprojectsignature",
})
_OOXML_NAME_DENY = re.compile(
    r"(^|/)(embeddings|activex|ole)/|oleobject\d*\.bin$|vbaproject|vbadata\.xml$|macrosheets/"
)
_RECORDINGS = {
    "mp3": ("audio/mpeg", "audio/mp3"), "m4a": ("audio/mp4", "audio/x-m4a"), "wav": ("audio/wav", "audio/x-wav"),
    "mp4": ("video/mp4",), "m4v": ("video/mp4", "video/x-m4v"), "mov": ("video/quicktime",),
}
_NON_XML_ALLOWED_SUFFIXES = ("printersettings", "obfuscatedfont", "fontdata")
_ODF_FORBIDDEN_ELEMENTS = {
    "scripts": "macro", "script": "macro", "event-listener": "macro", "event-listeners": "macro",
    "dde-source": "external_data", "dde-links": "external_data", "table-source": "external_data",
    "cell-range-source": "external_data", "section-source": "external_data", "plugin": "external_reference",
    "connection-data": "external_data", "data-source": "external_data", "object": "embedded_object",
    "object-ole": "embedded_object", "encryption-data": "encrypted", "applet": "external_reference",
    "floating-frame": "external_reference",
}
_ODF_FORMULA_ATTRIBUTES = frozenset({"formula", "condition", "expression"})
_ODF_ALLOWED_PREFIXES = ("pictures/", "thumbnails/", "fonts/", "media/")


# --- helpers ---------------------------------------------------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _namespace(tag: str) -> str:
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _safe_name(name: str, limits: Limits) -> bool:
    if not name or len(name) > limits.name_length or "\x00" in name or "\\" in name:
        return False
    if name.startswith(("/", "//")) or re.match(r"^[A-Za-z]:", name):
        return False
    return not any(part in ("..", ".") for part in name.split("/"))


def _decoded_escapes_package(href: str) -> bool:
    """A percent-encoded name must not turn into a path outside the package when decoded (review L3)."""
    # Different consumers may decode at different stages. Bound work and reject ambiguous nesting.
    for _ in range(3):
        decoded = unquote(href).strip()
        if decoded == href:
            return False
        if (".." in decoded.split("/") or "\\" in decoded or _HAS_SCHEME.match(decoded)
                or decoded.startswith("/") or any(c in decoded for c in "\r\n\t\0")):
            return True
        href = decoded
    return "%" in href


def _internal_href(href: str, names: set[str]) -> bool:
    """True only for a reference that stays inside the package and exists there."""
    if not href or href.startswith("#"):
        return True
    if _HAS_SCHEME.match(href) or href.startswith(("/", "\\", "//")) or "\\" in href or _decoded_escapes_package(href):
        return False
    target = href[2:] if href.startswith("./") else href
    if ".." in target.split("/"):
        return False
    folder = target.rstrip("/") + "/"
    return target in names or any(name.startswith(folder) for name in names)


def _external_url(value: str) -> bool:
    """A value that names something outside the package: a scheme, a UNC or absolute path, a drive."""
    text = value.strip()
    if text.startswith("#") or _LOCAL_SLIDE_ACTION.fullmatch(text):
        return False
    return _decoded_escapes_package(text) or bool(_HAS_SCHEME.match(text)) or text.startswith(("\\\\", "//", "/", "\\"))


def _read_part(archive: zipfile.ZipFile, name: str, limit: int) -> bytes | None:
    """Reads at most `limit` bytes. None if the part is larger (the declared size is not trusted)."""
    with archive.open(name) as handle:
        data = handle.read(limit + 1)
    return None if len(data) > limit else data


def _xml_guard(data: bytes, part: str, findings: list[Finding]) -> bool:
    """False (with a finding) if the part must not be parsed."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in data[:64]:
        findings.append(Finding("xml_encoding", part))
        return False
    declared = _XML_DECLARATION.match(data[:400])
    if declared and declared.group(1).lower() not in (b"utf-8", b"utf8", b"us-ascii", b"ascii"):
        findings.append(Finding("xml_encoding", part, "declared"))
        return False
    if _DOCTYPE.search(data):
        findings.append(Finding("xml_entities", part))
        return False
    return True


def _walk(data: bytes, part: str, limits: Limits, findings: list[Finding]):  # type: ignore[no-untyped-def]
    """Yields (event, element) with a depth bound. A parse failure is a finding, not an exception."""
    depth = 0
    try:
        for event, element in ET.iterparse(io.BytesIO(data), events=("start", "end")):  # noqa: S314 - DTDs refused above
            if event == "start":
                depth += 1
                if depth > limits.xml_depth:
                    findings.append(Finding("xml_too_deep", part))
                    return
            else:
                depth -= 1
            yield event, element
    except ET.ParseError:
        findings.append(Finding("malformed", part))


def _formula_findings(formula: str, part: str, findings: list[Finding]) -> None:
    """HYPERLINK() only makes a link the user can click; everything else external is refused."""
    # A computed target can assemble a UNC or service URL from harmless-looking cells.
    # Only a complete literal first argument is eligible for the clickable-link exception.
    literal = re.compile(r'HYPERLINK\s*\(\s*"([^"]*)"\s*(?=[,;)])', re.IGNORECASE)
    for match in literal.finditer(formula):
        if not _SAFE_HYPERLINK.match(match.group(1)) and not match.group(1).startswith("#"):
            findings.append(Finding("unsafe_hyperlink", part, "formula"))
    remainder = literal.sub("(", formula)
    if re.search(r"HYPERLINK\s*\(", remainder, re.IGNORECASE):
        findings.append(Finding("unsafe_hyperlink", part, "computed formula target"))
    if _FORMULA_EXTERNAL.search(remainder):
        findings.append(Finding("external_data", part, "formula"))


def _attribute_findings(attributes: dict[str, str], part: str, findings: list[Finding],
                        allow_hyperlink: bool) -> None:
    """Checks every attribute by its namespace-resolved local name (never by prefix)."""
    for attribute, value in attributes.items():
        key = _local(attribute)
        if _SCRIPT_URL.match(value):
            findings.append(Finding("macro", part, "script url"))
        elif key in _URL_ATTRIBUTES and _external_url(value):
            if allow_hyperlink and key == "href" and _SAFE_HYPERLINK.match(value.strip()):
                continue
            findings.append(Finding("unsafe_hyperlink" if allow_hyperlink else "external_reference", part, key))


# --- archive level ---------------------------------------------------------------------------------------------------

def _check_archive(archive: zipfile.ZipFile, limits: Limits, findings: list[Finding]) -> list[zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > limits.entries:
        findings.append(Finding("too_many_entries"))
        return []
    seen: set[str] = set()
    total = 0
    for info in infos:
        name = info.filename
        # zipfile rewrites backslashes on Windows; the name as stored is what other readers see.
        if not _safe_name(info.orig_filename, limits):
            findings.append(Finding("unsafe_name", detail="path"))
            continue
        if not info.flag_bits & 0x800 and not info.orig_filename.isascii():
            findings.append(Finding("unsafe_name", detail="encoding"))
        folded = name.casefold()
        if folded in seen:
            findings.append(Finding("duplicate_name"))
        seen.add(folded)
        if info.flag_bits & 0x1:
            findings.append(Finding("encrypted", name))
        if info.file_size > limits.entry_bytes:
            findings.append(Finding("expansion_limit", name, "entry"))
        total += info.file_size
        ratio = info.file_size / info.compress_size if info.compress_size else 0
        if ratio > limits.compression_ratio and info.file_size > 1024 * 1024:
            findings.append(Finding("compression_ratio", name))
    if total > limits.total_uncompressed_bytes:
        findings.append(Finding("expansion_limit", detail="total"))
    return infos


def _check_layout(handle: BinaryIO, archive: zipfile.ZipFile, infos: list[zipfile.ZipInfo],
                  findings: list[Finding]) -> None:
    """One local header per central entry, contiguous, same names and methods, no comment (review M3).

    Gaps, extra local headers, leading data or a comment are where two readers can disagree about the entries.
    """
    if archive.comment:
        findings.append(Finding("malformed", detail="archive comment"))
        return
    ordered = sorted(infos, key=lambda info: info.header_offset)
    expected = 0
    for info in ordered:
        if info.header_offset != expected:
            findings.append(Finding("malformed", detail="gap or overlap"))
            return
        handle.seek(info.header_offset)
        header = handle.read(30)
        if len(header) < 30 or header[:4] != b"PK\x03\x04":
            findings.append(Finding("malformed", detail="local header"))
            return
        flags, method = struct.unpack("<HH", header[6:10])
        name_length, extra_length = struct.unpack("<HH", header[26:30])
        raw_name = handle.read(name_length)
        coding = "utf-8" if flags & 0x800 else "cp437"
        if raw_name.decode(coding, "replace") != info.orig_filename or method != info.compress_type:
            findings.append(Finding("malformed", detail="local header differs"))
            return
        end = info.header_offset + 30 + name_length + extra_length + info.compress_size
        if flags & 0x8:
            handle.seek(end)
            end += 16 if handle.read(4) == b"PK\x07\x08" else 12
        expected = end
    if expected != archive.start_dir:
        findings.append(Finding("malformed", detail="data outside entries"))


def _verify_streamed_sizes(archive: zipfile.ZipFile, infos: list[zipfile.ZipInfo], limits: Limits,
                           findings: list[Finding]) -> None:
    """The sizes in a ZIP header can be false. Count what is really produced, with a hard cap."""
    budget = limits.total_uncompressed_bytes
    for info in infos:
        if info.is_dir():
            continue
        produced = 0
        with archive.open(info) as handle:
            while chunk := handle.read(1024 * 1024):
                produced += len(chunk)
                budget -= len(chunk)
                if produced > limits.entry_bytes or budget < 0:
                    findings.append(Finding("expansion_limit", info.filename, "streamed"))
                    return


# --- OOXML -----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Relationship:
    kind: str
    target: str
    external: bool


def _content_types(
    archive: zipfile.ZipFile, limits: Limits, findings: list[Finding]
) -> tuple[dict[str, str], dict[str, str]]:
    data = _read_part(archive, "[Content_Types].xml", limits.inspected_part_bytes)
    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    if data is None or not _xml_guard(data, "[Content_Types].xml", findings):
        findings.append(Finding("part_too_large" if data is None else "malformed", "[Content_Types].xml"))
        return defaults, overrides
    for event, element in _walk(data, "[Content_Types].xml", limits, findings):
        if event != "end":
            continue
        if _local(element.tag) == "Default":
            defaults[element.get("Extension", "").lower()] = element.get("ContentType", "")
        elif _local(element.tag) == "Override":
            overrides[element.get("PartName", "").lstrip("/").lower()] = element.get("ContentType", "")
    return defaults, overrides


def _resolve(owner: str, target: str) -> str | None:
    """Package-relative path of an internal target, or None if it leaves the package."""
    if target != target.strip() or any(c in target for c in "\r\n\t"):
        return None
    if _HAS_SCHEME.match(target) or target.startswith(("\\\\", "//")) or "\\" in target:
        return None
    if _decoded_escapes_package(target):
        return None
    joined = target.lstrip("/") if target.startswith("/") else posixpath.join(posixpath.dirname(owner), target)
    normal = posixpath.normpath(joined)
    return None if normal.startswith("..") else normal


def _read_relationships(archive: zipfile.ZipFile, names: set[str], limits: Limits, findings: list[Finding],
                        stats: dict[str, int], macro: _Macros | None = None,
                        main: str = "") -> dict[str, dict[str, _Relationship]]:
    result: dict[str, dict[str, _Relationship]] = {}
    for name in sorted(n for n in names if n.lower().endswith(".rels")):
        data = _read_part(archive, name, limits.inspected_part_bytes)
        if data is None:
            findings.append(Finding("part_too_large", name))
            continue
        if not _xml_guard(data, name, findings):
            continue
        owner = re.sub(r"(^|/)_rels/([^/]*)\.rels$", lambda m: m.group(1) + m.group(2), name)
        table: dict[str, _Relationship] = {}
        for event, element in _walk(data, name, limits, findings):
            if event != "end" or _local(element.tag) != "Relationship":
                continue
            stats["relationships"] = stats.get("relationships", 0) + 1
            kind, target = element.get("Type", ""), element.get("Target", "")
            identifier = element.get("Id", "")
            mode = element.get("TargetMode", "Internal")
            if not identifier or identifier in table or mode not in ("Internal", "External"):
                findings.append(Finding("external_reference", name, "ambiguous relationship"))
                continue
            external = mode == "External"
            lowered = kind.lower()
            last = lowered.rsplit("/", 1)[-1]
            for needle, code in _RELATIONSHIP_DENY:
                if not last.startswith(needle):
                    continue
                # A VBA project is allowed only from the main part, and its signature only from the project.
                if needle == "vbaproject" and macro is not None and not external and (
                    (last == "vbaproject" and owner.lower() == main)
                    or (last == "vbaprojectsignature" and owner.lower().endswith("vbaproject.bin"))
                ):
                    resolved = _resolve(owner, target)
                    if resolved:
                        macro.targets.add(resolved.lower())
                    continue
                findings.append(Finding(code, name, kind.rsplit("/", 1)[-1][:40]))
            if external:
                if lowered.endswith("/hyperlink"):
                    if not _SAFE_HYPERLINK.match(target) and not target.startswith("#"):
                        findings.append(Finding("unsafe_hyperlink", name))
                else:
                    findings.append(Finding("external_reference", name, kind.rsplit("/", 1)[-1][:40]))
            elif _resolve(owner, target) is None:
                findings.append(Finding("external_reference", name, "target leaves the package"))
            table[identifier] = _Relationship(kind, target, external)
        result[owner.lower()] = table
    return result


def _is_recording(name: str, kind: str) -> bool:
    """Sound or video inside a presentation. It is stored, not run; the type and the ending must agree."""
    match = re.fullmatch(r"ppt/media/[a-z0-9_ -]+\.(mp3|m4a|wav|mp4|m4v|mov)", name)
    return match is not None and kind in _RECORDINGS[match[1]]


def _scan_ooxml_xml(name: str, data: bytes, relationships: dict[str, _Relationship], limits: Limits,
                    findings: list[Finding]) -> None:
    fields: list[list[str]] = []
    loose: list[str] = []  # instruction text outside any field markers, joined at the end
    for event, element in _walk(data, name, limits, findings):
        if event != "end":
            continue
        local = _local(element.tag)
        code = _OOXML_ELEMENTS.get(local)
        if code:
            findings.append(Finding(code, name, local))
        attributes: dict[str, str] = {}
        for attribute, value in element.attrib.items():
            if _namespace(attribute) in _R_NAMESPACES:
                rel = relationships.get(value)
                if rel is not None and rel.external and not (
                    local in _HYPERLINK_ELEMENTS and rel.kind.lower().endswith("/hyperlink")
                ):
                    findings.append(Finding("external_reference", name, "relationship used as " + local[:30]))
            else:
                attributes[attribute] = value
            if _local(attribute) == "instr" and _FIELD_EXTERNAL.search(value):
                findings.append(Finding("external_reference", name, "field"))
        _attribute_findings(attributes, name, findings, allow_hyperlink=local in _HYPERLINK_ELEMENTS)
        if local == "fldChar":
            kind = next((v for a, v in element.attrib.items() if _local(a) == "fldCharType"), "")
            if kind == "begin":
                fields.append([])
            elif kind == "end" and fields and _FIELD_EXTERNAL.search("".join(fields.pop())):
                findings.append(Finding("external_reference", name, "field"))
        elif local in ("instrText", "delInstrText"):
            text = element.text or ""
            (fields[-1] if fields else loose).append(text)
        elif local in _FORMULA_ELEMENTS and element.text:
            _formula_findings(html_unescape(element.text), name, findings)
        element.clear()
    for unfinished in [*fields, loose]:
        if _FIELD_EXTERNAL.search("".join(unfinished)):
            findings.append(Finding("external_reference", name, "field"))


def _check_ooxml(archive: zipfile.ZipFile, names: set[str], extension: str, limits: Limits,
                 findings: list[Finding], stats: dict[str, int], macro: _Macros | None = None) -> None:
    lowered_names = {name.lower(): name for name in names}
    if names & {"mimetype", "content.xml"} or any(n.lower().startswith("meta-inf/") for n in names):
        findings.append(Finding("type_mismatch", detail="mixed package"))
        return
    if "[Content_Types].xml" not in names or "_rels/.rels" not in names:
        findings.append(Finding("type_mismatch"))
        return
    defaults, overrides = _content_types(archive, limits, findings)

    def content_type(part: str) -> str | None:
        extension_type = defaults.get(part.rsplit(".", 1)[-1].lower() if "." in part else "")
        return overrides.get(part.lower()) or extension_type

    main = EXTENSION_KIND[extension][1]
    macro_format = extension in _MACRO_EXTENSIONS
    relationships = _read_relationships(archive, names, limits, findings, stats, macro if macro_format else None, main)
    root = relationships.get("", {})
    named = [rel for rel in root.values() if rel.kind.lower().endswith("/officedocument") and not rel.external]
    if len(named) != 1 or (_resolve("", named[0].target) or "").lower() != main:
        findings.append(Finding("type_mismatch", detail="main part"))
        return
    main_type = (content_type(main) or "").lower()
    if "macroenabled" in main_type and not macro_format:
        # A macro-enabled package under a macro-free extension is deceptive: refused.
        findings.append(Finding("macro", main, "macro-enabled document type"))
        return
    expected_type = _MACRO_MAIN_TYPE[extension] if macro_format else _MAIN_CONTENT_TYPE[extension]
    if main_type != expected_type or main not in lowered_names:
        findings.append(Finding("type_mismatch", detail="main content type"))
        return
    for name in sorted(names):
        if name == "[Content_Types].xml" or name.endswith("/"):
            continue
        lowered = name.lower()
        kind = (content_type(name) or "").lower()
        # Only the part that an allowed relationship points to, with exactly the VBA content type, and which is not
        # XML, is opaque. Everything else (whatever its name) goes through the normal checks.
        is_vba = kind in _VBA_TYPES and lowered in (macro.targets if macro is not None else ())
        if is_vba and macro is not None and macro_format:
            blob = _read_part(archive, name, limits.inspected_part_bytes)
            if blob is None:
                findings.append(Finding("part_too_large", name))
                continue
            signature = kind.endswith("signature")
            label = "vba-signature" if signature else "vba-project"
            macro.add(name, label, blob)
            macro.signed = macro.signed or signature
            continue
        rels_owner = re.sub(r"(^|/)_rels/([^/]*)\.rels$", lambda m: m.group(1) + m.group(2), lowered)
        own_rels = macro is not None and lowered.endswith(".rels") and rels_owner in macro.targets
        if _OOXML_NAME_DENY.search(lowered) and not own_rels and not (
            macro_format and kind == "application/vnd.ms-word.vbadata+xml" and lowered.endswith("vbadata.xml")
        ):
            code = "macro" if "vba" in lowered or "macro" in lowered else "embedded_object"
            findings.append(Finding(code, name, "name"))
        if not kind:
            findings.append(Finding("unsupported_part", name, "no content type"))
            continue
        for needle, code in _CONTENT_TYPE_DENY:
            if needle == "macroenabled" and macro_format and lowered == main:
                continue  # the main part of a macro-enabled format has this type by definition
            if needle in kind:
                findings.append(Finding(code, name, "content type"))
        is_xml = kind.endswith(("+xml", "/xml")) or lowered.endswith((".rels", ".svg"))
        if is_xml:
            data = _read_part(archive, name, limits.inspected_part_bytes)
            if data is None:
                findings.append(Finding("part_too_large", name))
            elif _xml_guard(data, name, findings):
                _scan_ooxml_xml(name, data, relationships.get(lowered, {}), limits, findings)
        elif not (kind.startswith(("image/", "font/")) or kind.endswith(_NON_XML_ALLOWED_SUFFIXES)
                  or _is_recording(lowered, kind)):
            findings.append(Finding("unsupported_part", name, "content type"))


def _scan_macro_index(name: str, data: bytes, limits: Limits, findings: list[Finding]) -> None:
    """Library index and dialog XML is read by LibreOffice at load: refuse linked libraries and external references."""
    for event, element in _walk(data, name, limits, findings):
        if event != "end":
            continue
        for attribute, value in element.attrib.items():
            key = _local(attribute)
            if (key == "link" and value.strip().lower() == "true") or (
                key == "href" and not value.startswith(("#",)) and not _internal_href(value, set())
            ):
                findings.append(Finding("external_reference", name, "linked library or reference"))
        element.clear()


# --- ODF -------------------------------------------------------------------------------------------------------------

def _scan_odf_xml(name: str, data: bytes, names: set[str], limits: Limits, findings: list[Finding],
                  stats: dict[str, int], macro: _Macros | None = None) -> None:
    for event, element in _walk(data, name, limits, findings):
        if event != "end":
            continue
        local = _local(element.tag)
        code = _ODF_FORBIDDEN_ELEMENTS.get(local)
        # LibreOffice writes an empty scripts element into every document; only one with content is a script.
        if local == "scripts" and len(element) == 0:
            code = ""
        if code:
            if macro is not None and code == "macro":
                # Event bindings are inert while macro execution is disabled; they are counted, not refused.
                macro.events += local == "event-listener"
                if local == "event-listener":
                    macro.bindings.append((name, "event", hashlib.sha256(
                        repr(sorted((_local(k), v) for k, v in element.attrib.items())).encode()).hexdigest()[:16]))
            else:
                findings.append(Finding(code, name, local))
        stats["elements"] = stats.get("elements", 0) + 1
        for attribute, value in element.attrib.items():
            key = _local(attribute)
            if _SCRIPT_URL.match(value):
                if macro is None or "location=document" not in value.lower() or not macro.parts:
                    findings.append(Finding("macro", name, "script url"))
                else:
                    macro.bindings.append((name, local, hashlib.sha256(value.encode()).hexdigest()[:16]))
            elif key in _ODF_FORMULA_ATTRIBUTES:
                _formula_findings(value, name, findings)
            elif key in _URL_ATTRIBUTES:
                if local == "a" and _SAFE_HYPERLINK.match(value.strip()):
                    continue
                if _internal_href(value, names):
                    continue
                findings.append(Finding("unsafe_hyperlink" if local == "a" else "external_reference", name, local))
        element.clear()


def _check_odf(archive: zipfile.ZipFile, infos: list[zipfile.ZipInfo], names: set[str], extension: str,
               limits: Limits, findings: list[Finding], stats: dict[str, int], macro: _Macros | None = None) -> None:
    expected = EXTENSION_KIND[extension][1]
    if "[Content_Types].xml" in names or "_rels/.rels" in names:
        findings.append(Finding("type_mismatch", detail="mixed package"))
        return
    first = infos[0] if infos else None
    if first is None or first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
        findings.append(Finding("malformed", "mimetype", "not first or not stored"))
        return
    declared = (_read_part(archive, "mimetype", 256) or b"").decode("ascii", "replace").strip()
    if declared != expected:
        findings.append(Finding("type_mismatch", "mimetype"))
        return
    if "content.xml" not in names or "META-INF/manifest.xml" not in names:
        findings.append(Finding("malformed", detail="missing content or manifest"))
        return
    for name in sorted(names):
        lowered = name.lower()
        if macro is not None and lowered in ("scripts/", "scripts/python/"):
            continue
        if macro is not None and lowered.startswith(("basic/", "dialogs/", "scripts/python/")):
            if not name.endswith("/"):
                blob = _read_part(archive, name, limits.inspected_part_bytes)
                if blob is None:
                    findings.append(Finding("part_too_large", name))
                else:
                    labels = {"basic/": "basic", "dialogs/": "dialog", "scripts/": "python"}
                    label = labels[lowered.split("/", 1)[0] + "/"]
                    macro.add(name, label, blob)
                    if lowered.endswith((".xml", ".xlb", ".xba", ".xdl")):
                        # LibreOffice writes one fixed, DTD-reference-only doctype; only that exact form is tolerated.
                        stripped = _LO_BASIC_DOCTYPE.sub(b"", blob, count=1)
                        if _xml_guard(stripped, name, findings):
                            _scan_macro_index(name, stripped, limits, findings)
        elif lowered.startswith(("basic/", "scripts/", "dialogs/")):
            findings.append(Finding("macro", name))
        elif lowered == "encrypted-package":
            findings.append(Finding("encrypted", name))
        elif re.fullmatch(r"(?:.+/)?[^/]+/(content|styles)\.xml", name) or re.match(r"object \d+(/|$)", lowered):
            findings.append(Finding("embedded_object", name, "sub-document or object"))
        elif lowered.endswith((".zip", ".docx", ".xlsx", ".pptx")):
            findings.append(Finding("embedded_object", name, "nested package"))
    for name in sorted(names):
        lowered = name.lower()
        if name == "mimetype" or name.endswith("/"):
            continue
        if macro is not None and lowered in ("meta-inf/documentsignatures.xml", "meta-inf/macrosignatures.xml"):
            macro.signed = True
        if macro is not None and lowered.startswith(("basic/", "dialogs/", "scripts/python/")):
            continue  # macro parts were inventoried above as opaque bytes; they are never parsed
        if lowered.endswith((".xml", ".rdf", ".svg")):
            data = _read_part(archive, name, limits.inspected_part_bytes)
            if data is None:
                findings.append(Finding("part_too_large", name))
            elif _xml_guard(data, name, findings):
                _scan_odf_xml(name, data, names, limits, findings, stats, macro)
        elif not lowered.startswith(_ODF_ALLOWED_PREFIXES) and not (
            macro is not None and lowered.startswith(("basic/", "dialogs/", "scripts/python/"))
        ):
            findings.append(Finding("unsupported_part", name))


# --- entry points ----------------------------------------------------------------------------------------------------

def validate_stream(
    handle: BinaryIO, extension: str, limits: Limits = DEFAULT_LIMITS, allow_macros: bool = False
) -> Result:
    result = Result()
    findings = result.findings
    extension = extension.lower()
    macro = _Macros() if allow_macros else None
    if extension in (".doc", ".xls", ".ppt", ".rtf", ".dot", ".xlt", ".pot"):
        findings.append(Finding("legacy_format"))
        return result
    if extension not in EXTENSION_KIND:
        findings.append(Finding("unsupported_extension"))
        return result
    result.kind = EXTENSION_KIND[extension][0]
    if extension in _MACRO_EXTENSIONS and macro is None:
        findings.append(Finding("macro", detail="macro-enabled format"))
        return result
    head = handle.read(8)
    handle.seek(0)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        findings.append(Finding("legacy_format"))
        return result
    if not head.startswith(b"PK\x03\x04"):
        findings.append(Finding("not_a_package"))
        return result
    try:
        with zipfile.ZipFile(handle) as archive:
            infos = _check_archive(archive, limits, findings)
            if any(f.code in ("too_many_entries", "unsafe_name", "duplicate_name") for f in findings):
                return result
            _check_layout(handle, archive, infos, findings)
            if findings:
                return result
            if not any(f.code in ("expansion_limit", "compression_ratio") for f in findings):
                _verify_streamed_sizes(archive, infos, limits, findings)
            if any(f.code in ("expansion_limit", "compression_ratio") for f in findings):
                return result
            names = {info.filename for info in infos}
            result.stats["entries"] = len(names)
            if result.kind == "ooxml":
                _check_ooxml(archive, names, extension, limits, findings, result.stats, macro)
            else:
                _check_odf(archive, infos, names, extension, limits, findings, result.stats, macro)
            if macro is not None:
                result.macros = macro.to_dict()
    except MemoryError:
        findings.append(Finding("part_too_large", detail="memory"))
    except Exception:  # noqa: BLE001 - zlib.error, struct.error, UnicodeDecodeError, ValueError: all mean "damaged"
        findings.append(Finding("malformed"))
    return result


def _unique(findings: list[Finding]) -> list[Finding]:
    return list(dict.fromkeys(findings))


def validate_file(path: Path, limits: Limits = DEFAULT_LIMITS, allow_macros: bool = False) -> Result:
    """Reads `path` once, in this process. The file is never written."""
    try:
        size = path.stat().st_size
    except OSError:
        return Result(findings=[Finding("malformed", detail="unreadable")])
    if size > limits.file_bytes:
        return Result(findings=[Finding("too_large")])
    try:
        with path.open("rb") as handle:
            result = validate_stream(handle, path.suffix, limits, allow_macros)
            handle.seek(0)
            result.sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        return Result(findings=[Finding("malformed", detail="unreadable")])
    result.findings[:] = _unique(result.findings)
    return result


def validate_isolated(path: Path, workdir: Path, limits: Limits = DEFAULT_LIMITS,
                      seconds: float = VALIDATION_SECONDS, allow_macros: bool = False) -> Result:
    """Validates in a separate, limited process (job object: memory and process count, a hard time limit).

    A document that exhausts time or memory is refused ("too_slow"), and the application process is not affected
    (review H5). Anything that goes wrong in the worker is a refusal, never an acceptance.
    """
    import threading
    import time

    from jobs.process_runner import python_command, run_worker, worker_environment
    from jobs.registry import JobFailed, JobStopped

    request = {
        "path": str(path), "allow_macros": allow_macros,
        "limits": {key: getattr(limits, key) for key in limits.__dataclass_fields__},
    }
    if sys.platform != "win32":
        return _validate_sandboxed(path, workdir, request, seconds)
    try:
        reply = run_worker(
            python_command("engine.validator_worker"),
            worker_environment(workdir, ()), workdir, request, VALIDATION_MEMORY_BYTES, 2, threading.Event(),
            time.monotonic() + seconds, lambda _: None,
        )
        result = Result.from_json(reply)
    except JobStopped:
        return Result(findings=[Finding("too_slow")])
    except (JobFailed, ValueError, TypeError, KeyError):
        return Result(findings=[Finding("malformed", detail="checker failed")])
    result.findings[:] = _unique(result.findings)
    return result


def _validate_sandboxed(path: Path, workdir: Path, request: dict[str, Any], seconds: float) -> Result:
    """The same check on a Mac or Linux: the worker runs in the parser sandbox and can read only a copy of the file."""
    import threading
    import time

    from core.private_dirs import ensure_private_directory
    from jobs import parser_boundary
    from jobs.process_runner import python_command, remove_workdir
    from jobs.registry import JobFailed, JobStopped

    folder = workdir / f"check-{secrets.token_hex(8)}"
    try:
        ensure_private_directory(folder)
        if not parser_boundary.sandbox_verified(folder):
            return Result(findings=[Finding("malformed", detail="checker failed")])
        copy = folder.resolve() / ("input" + path.suffix)
        shutil.copyfile(path, copy)
        reply = parser_boundary.posix_worker().run(
            python_command("engine.validator_worker"), parser_boundary.worker_environment(folder), folder.resolve(),
            {**request, "path": str(copy)}, VALIDATION_MEMORY_BYTES, threading.Event(),
            time.monotonic() + seconds, lambda _: None,
        )
        result = Result.from_json(reply)
    except JobStopped:
        return Result(findings=[Finding("too_slow")])
    except (JobFailed, OSError, ValueError, TypeError, KeyError):
        return Result(findings=[Finding("malformed", detail="checker failed")])
    finally:
        remove_workdir(folder)
    result.findings[:] = _unique(result.findings)
    return result


@dataclass(frozen=True)
class PreparedDocument:
    copy: Path
    sha256: str
    kind: str


def prepare_for_opening(source: Path, temp_root: Path, limits: Limits = DEFAULT_LIMITS,
                        isolated: bool = True, allow_macros: bool = False) -> PreparedDocument:
    """Copies the file once into a new private folder with a size cap, validates that COPY, returns it.

    Raises DocumentRejected with plain-language reasons. The original is only read. The caller removes
    `copy.parent` when finished. The hash lets the caller confirm the original still equals what was checked.
    Whatever fails, the private copy is removed.
    """
    from core.private_dirs import ensure_private_directory

    folder = ensure_private_directory(temp_root / f"validate-{secrets.token_hex(8)}")
    keep = False
    try:
        copy = folder / ("document" + source.suffix.lower())
        digest = hashlib.sha256()
        copied = 0
        try:
            with source.open("rb") as origin, copy.open("xb") as target:
                while chunk := origin.read(1024 * 1024):
                    copied += len(chunk)
                    if copied > limits.file_bytes:
                        raise DocumentRejected(Result(findings=[Finding("too_large")]))
                    digest.update(chunk)
                    target.write(chunk)
        except OSError as error:
            raise DocumentRejected(Result(findings=[Finding("malformed", detail="unreadable")])) from error
        result = (
            validate_isolated(copy, folder, limits, allow_macros=allow_macros)
            if isolated else validate_file(copy, limits, allow_macros)
        )
        if result.accepted and result.sha256 != digest.hexdigest():
            result = Result(findings=[Finding("malformed", detail="changed while copying")])
        if not result.accepted:
            raise DocumentRejected(result)
        keep = True
        return PreparedDocument(copy, result.sha256, result.kind)
    finally:
        if not keep:
            shutil.rmtree(folder, ignore_errors=True)
