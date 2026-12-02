"""Structural validation of an existing document before any LibreOffice process sees it (ADR 0003, layers 1 to 4).

This is ONE security layer. It is not a sandbox and not a network control: a document can pass it and still exploit
a parser flaw, and references built by formulas at run time cannot be found by structure. The network and process
controls are separate requirements. A rejection is an explanation to the user, never a silent change: documents are
never repaired or stripped, and the original file is only read.

Standard library only. Formats: DOCX, XLSX, PPTX, ODT, ODS, ODP. Everything else is refused with a reason.
"""

import hashlib
import io
import re
import secrets
import shutil
import zipfile
from dataclasses import dataclass, field
from html import unescape as html_unescape
from pathlib import Path
from typing import BinaryIO
from xml.etree import ElementTree as ET

from core.private_dirs import ensure_private_directory


@dataclass(frozen=True)
class Limits:
    """Initial values, to be tuned with measured legitimate documents (ADR 0003)."""

    file_bytes: int = 100 * 1024 * 1024
    entries: int = 5000
    total_uncompressed_bytes: int = 500 * 1024 * 1024
    entry_bytes: int = 200 * 1024 * 1024
    compression_ratio: int = 200
    # Parts the validator reads in full. Larger XML parts are refused as not inspectable.
    inspected_part_bytes: int = 64 * 1024 * 1024
    xml_depth: int = 256
    name_length: int = 260


DEFAULT_LIMITS = Limits()
EXTENSION_KIND = {
    ".docx": ("ooxml", "word/document.xml"), ".xlsx": ("ooxml", "xl/workbook.xml"),
    ".pptx": ("ooxml", "ppt/presentation.xml"),
    ".odt": ("odf", "application/vnd.oasis.opendocument.text"),
    ".ods": ("odf", "application/vnd.oasis.opendocument.spreadsheet"),
    ".odp": ("odf", "application/vnd.oasis.opendocument.presentation"),
}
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
class Result:
    kind: str = ""
    sha256: str = ""
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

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


class DocumentRejected(Exception):
    def __init__(self, result: Result) -> None:
        super().__init__("document_rejected")
        self.result = result


# --- helpers ---------------------------------------------------------------------------------------------------------

_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_SAFE_HYPERLINK = re.compile(r"^(https?://|mailto:)", re.IGNORECASE)
_HAS_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FORMULA_EXTERNAL = re.compile(
    r"(WEBSERVICE|\bRTD\s*\(|\bDDE\s*\(|\bDDEAUTO|FILTERXML\s*\(|://|\\\\|'file:|\bfile:)", re.IGNORECASE
)
_FIELD_EXTERNAL = re.compile(r"\b(INCLUDEPICTURE|INCLUDETEXT|LINK|DDEAUTO|DDE|IMPORT|AUTOTEXT)\b", re.IGNORECASE)
_RELS_EXTERNAL_OWNER = re.compile(r"r:(link|embed|pict)=\"([^\"]+)\"")
_ODF_FORBIDDEN_ELEMENTS = {
    "scripts": "macro", "script": "macro", "event-listener": "macro", "event-listeners": "macro",
    "dde-source": "external_data", "dde-links": "external_data", "table-source": "external_data",
    "cell-range-source": "external_data", "section-source": "external_data",
    "plugin": "external_reference", "connection-data": "external_data", "data-source": "external_data",
}
_OOXML_FORBIDDEN_PARTS = (
    (re.compile(r"(^|/)vbaproject(signature)?\.bin$|(^|/)vbadata\.xml$|(^|/)macrosheets/"), "macro"),
    (re.compile(r"(^|/)(embeddings|activex|ole)/|oleobject\d*\.bin$|\.ocx$"), "embedded_object"),
    (re.compile(r"(^|/)externallinks/|(^|/)connections\.xml$|(^|/)querytables/|(^|/)webextensions/"), "external_data"),
)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _safe_name(name: str, limits: Limits) -> bool:
    if not name or len(name) > limits.name_length or "\x00" in name or "\\" in name:
        return False
    if name.startswith(("/", "//")) or re.match(r"^[A-Za-z]:", name):
        return False
    return not any(part in ("..", ".") for part in name.split("/"))


def _internal_href(href: str, names: set[str]) -> bool:
    """True only for a reference that stays inside the package and exists there."""
    if not href or href.startswith("#"):
        return True
    if _HAS_SCHEME.match(href) or href.startswith(("/", "\\", "//")) or "\\" in href:
        return False
    target = href[2:] if href.startswith("./") else href
    if ".." in target.split("/"):
        return False
    folder = target.rstrip("/") + "/"
    return target in names or any(name.startswith(folder) for name in names)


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


# --- format checks ---------------------------------------------------------------------------------------------------

def _check_ooxml(archive: zipfile.ZipFile, names: set[str], extension: str, limits: Limits,
                 findings: list[Finding], stats: dict[str, int]) -> None:
    main = EXTENSION_KIND[extension][1]
    if "[Content_Types].xml" not in names or main not in names:
        findings.append(Finding("type_mismatch"))
        return
    for name in sorted(names):
        lowered = name.casefold()
        for pattern, code in _OOXML_FORBIDDEN_PARTS:
            if pattern.search(lowered):
                findings.append(Finding(code, name))
        if lowered.endswith((".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp")):
            findings.append(Finding("embedded_object", name, "nested package"))
    types = _read_part(archive, "[Content_Types].xml", limits.inspected_part_bytes) or b""
    if _xml_guard(types, "[Content_Types].xml", findings) and b"macroEnabled" in types:
        findings.append(Finding("macro", "[Content_Types].xml", "macro-enabled type"))
    external_ids: dict[str, set[str]] = {}
    rels = [n for n in sorted(names) if n.casefold().endswith(".rels")]
    for name in rels:
        data = _read_part(archive, name, limits.inspected_part_bytes)
        if data is None:
            findings.append(Finding("part_too_large", name))
            continue
        if not _xml_guard(data, name, findings):
            continue
        owner = re.sub(r"(^|/)_rels/([^/]+)\.rels$", lambda m: m.group(1) + m.group(2), name)
        for event, element in _walk(data, name, limits, findings):
            if event != "end" or _local(element.tag) != "Relationship":
                continue
            stats["relationships"] = stats.get("relationships", 0) + 1
            if element.get("TargetMode", "").casefold() != "external":
                continue
            target, kind = element.get("Target", ""), element.get("Type", "")
            if kind.endswith("/hyperlink"):
                if not _SAFE_HYPERLINK.match(target):
                    findings.append(Finding("unsafe_hyperlink", name))
                external_ids.setdefault(owner, set()).add(element.get("Id", ""))
            else:
                findings.append(Finding("external_reference", name, kind.rsplit("/", 1)[-1][:40]))
    for name in sorted(names):
        lowered = name.casefold()
        if lowered.endswith((".xml", ".vml")) and lowered != "[content_types].xml":
            data = _read_part(archive, name, limits.inspected_part_bytes)
            if data is None:
                findings.append(Finding("part_too_large", name))
                continue
            if _xml_guard(data, name, findings):
                _scan_ooxml_part(name, data, external_ids.get(name, set()), findings)


def _formula_findings(formula: str, part: str, findings: list[Finding]) -> None:
    """HYPERLINK() only makes a link the user can click; everything else external is refused."""
    for match in re.finditer(r'HYPERLINK\(\s*"([^"]*)"', formula, re.IGNORECASE):
        if not _SAFE_HYPERLINK.match(match.group(1)) and not match.group(1).startswith("#"):
            findings.append(Finding("unsafe_hyperlink", part, "formula"))
    remainder = re.sub(r'HYPERLINK\(\s*"[^"]*"', "HYPERLINK(", formula, flags=re.IGNORECASE)
    if _FORMULA_EXTERNAL.search(remainder):
        findings.append(Finding("external_data", part, "formula"))


_OOXML_ELEMENTS = {
    "altChunk": "external_reference", "attachedTemplate": "external_reference", "subDoc": "external_reference",
    "externalReference": "external_data", "oleObj": "embedded_object", "control": "embedded_object",
    "OLEObject": "embedded_object",
}


def _scan_ooxml_part(name: str, data: bytes, hyperlink_ids: set[str], findings: list[Finding]) -> None:
    text = data.decode("utf-8", "replace")
    lowered = name.casefold()
    elements = "|".join(_OOXML_ELEMENTS)
    for match in re.finditer(rf"<(?:\w+:)?({elements})\b", text):
        findings.append(Finding(_OOXML_ELEMENTS[match.group(1)], name, match.group(1)))
    # Word often splits a field instruction over several runs, so the runs are joined before looking.
    instructions = [m.group(1) for m in re.finditer(r'(?:w:)?instr="([^"]*)"', text)]
    joined = "".join(m.group(1) for m in re.finditer(r"<(?:\w+:)?instrText[^>]*>([^<]*)<", text))
    for instruction in [*instructions, joined]:
        if _FIELD_EXTERNAL.search(instruction):
            findings.append(Finding("external_reference", name, "field"))
    # VML links are attributes, not relationships.
    if lowered.endswith(".vml") or "urn:schemas-microsoft-com:vml" in text:
        for match in re.finditer(r"\b(?:o:href|href|src)=\"([^\"]*)\"", text):
            if _HAS_SCHEME.match(match.group(1)) or match.group(1).startswith(("\\\\", "//")):
                findings.append(Finding("external_reference", name, "vml"))
    # A relationship that is a hyperlink must not be used as an image or object link.
    for match in _RELS_EXTERNAL_OWNER.finditer(text):
        if match.group(2) in hyperlink_ids:
            findings.append(Finding("external_reference", name, "hyperlink used as content"))
    if lowered.startswith("xl/worksheets/") or lowered == "xl/workbook.xml":
        for match in re.finditer(r"<(?:\w+:)?f\b[^>]*>([^<]*)<", text):
            _formula_findings(html_unescape(match.group(1)), name, findings)


def _check_odf(archive: zipfile.ZipFile, infos: list[zipfile.ZipInfo], names: set[str], extension: str,
               limits: Limits, findings: list[Finding], stats: dict[str, int]) -> None:
    expected = EXTENSION_KIND[extension][1]
    first = infos[0] if infos else None
    if first is None or first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
        findings.append(Finding("malformed", "mimetype", "not first or not stored"))
        return
    declared = (_read_part(archive, "mimetype", 256) or b"").decode("ascii", "replace").strip()
    if declared != expected:
        findings.append(Finding("type_mismatch", "mimetype"))
        return
    for name in sorted(names):
        lowered = name.casefold()
        if lowered.startswith(("basic/", "scripts/", "dialogs/")):
            findings.append(Finding("macro", name))
        if lowered.endswith((".zip", ".docx", ".xlsx", ".pptx")):
            findings.append(Finding("embedded_object", name, "nested package"))
    for name in ("content.xml", "styles.xml", "settings.xml", "meta.xml", "META-INF/manifest.xml"):
        if name not in names:
            continue
        data = _read_part(archive, name, limits.inspected_part_bytes)
        if data is None:
            findings.append(Finding("part_too_large", name))
            continue
        if not _xml_guard(data, name, findings):
            continue
        for event, element in _walk(data, name, limits, findings):
            if event != "end":
                continue
            _scan_odf_element(name, element, names, findings, stats)
            element.clear()
    # Sub-documents (embedded objects) have their own content parts.
    for name in sorted(names):
        if re.fullmatch(r"[^/]+/(content|styles)\.xml", name):
            findings.append(Finding("embedded_object", name, "sub-document"))


def _scan_odf_element(part: str, element: ET.Element, names: set[str], findings: list[Finding],
                      stats: dict[str, int]) -> None:
    local = _local(element.tag)
    code = _ODF_FORBIDDEN_ELEMENTS.get(local)
    # LibreOffice writes an empty scripts element into every document; only one with content is a script.
    if local == "scripts" and len(element) == 0:
        code = ""
    if code:
        findings.append(Finding(code, part, local))
    stats["elements"] = stats.get("elements", 0) + 1
    for attribute, value in element.attrib.items():
        key = _local(attribute)
        if key == "href" and attribute.endswith("}href"):
            if local == "a":
                if not _SAFE_HYPERLINK.match(value) and not _internal_href(value, names):
                    findings.append(Finding("unsafe_hyperlink", part))
            elif not _internal_href(value, names):
                findings.append(Finding("external_reference", part, local))
        elif key == "formula":
            _formula_findings(value, part, findings)
        elif key in ("script", "language") and local == "event-listener":
            findings.append(Finding("macro", part))


# --- entry point -----------------------------------------------------------------------------------------------------

def validate_stream(handle: BinaryIO, extension: str, limits: Limits = DEFAULT_LIMITS) -> Result:
    result = Result()
    findings = result.findings
    extension = extension.lower()
    if extension in (".doc", ".xls", ".ppt", ".rtf", ".dot", ".xlt", ".pot"):
        findings.append(Finding("legacy_format"))
        return result
    if extension not in EXTENSION_KIND:
        findings.append(Finding("unsupported_extension"))
        return result
    result.kind = EXTENSION_KIND[extension][0]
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
            if findings and any(f.code in ("too_many_entries", "unsafe_name", "duplicate_name") for f in findings):
                return result
            if not any(f.code in ("expansion_limit", "compression_ratio") for f in findings):
                _verify_streamed_sizes(archive, infos, limits, findings)
            if any(f.code in ("expansion_limit", "compression_ratio") for f in findings):
                return result
            names = {info.filename for info in infos}
            result.stats["entries"] = len(names)
            if result.kind == "ooxml":
                _check_ooxml(archive, names, extension, limits, findings, result.stats)
            else:
                _check_odf(archive, infos, names, extension, limits, findings, result.stats)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, NotImplementedError, RuntimeError):
        findings.append(Finding("malformed"))
    return result


def _unique(findings: list[Finding]) -> list[Finding]:
    return list(dict.fromkeys(findings))


def validate_file(path: Path, limits: Limits = DEFAULT_LIMITS) -> Result:
    """Reads `path` once. The file is never written."""
    try:
        size = path.stat().st_size
    except OSError:
        return Result(findings=[Finding("malformed", detail="unreadable")])
    if size > limits.file_bytes:
        return Result(findings=[Finding("too_large")])
    try:
        with path.open("rb") as handle:
            result = validate_stream(handle, path.suffix, limits)
            handle.seek(0)
            result.sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        return Result(findings=[Finding("malformed", detail="unreadable")])
    result.findings[:] = _unique(result.findings)
    return result


@dataclass(frozen=True)
class PreparedDocument:
    copy: Path
    sha256: str
    kind: str


def prepare_for_opening(source: Path, temp_root: Path, limits: Limits = DEFAULT_LIMITS) -> PreparedDocument:
    """Copies the file once into a new private folder with a size cap, validates that COPY, returns it.

    Raises DocumentRejected with plain-language reasons. The original is only read. The caller removes
    `copy.parent` when finished. The hash lets the caller confirm the original still equals what was checked.
    """
    folder = ensure_private_directory(temp_root / f"validate-{secrets.token_hex(8)}")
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
        result = validate_file(copy, limits)
        if result.sha256 != digest.hexdigest():
            raise DocumentRejected(Result(findings=[Finding("malformed", detail="changed while copying")]))
        if not result.accepted:
            raise DocumentRejected(result)
    except (DocumentRejected, OSError) as error:
        shutil.rmtree(folder, ignore_errors=True)
        if isinstance(error, DocumentRejected):
            raise
        raise DocumentRejected(Result(findings=[Finding("malformed", detail="unreadable")])) from error
    return PreparedDocument(copy, result.sha256, result.kind)
