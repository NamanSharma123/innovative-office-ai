"""Reading, creating and editing LibreOffice Basic modules as TEXT in a private working copy (ADDENDUM-002).

Nothing here runs a macro, starts LibreOffice or changes the macro policy. Only ODF packages are handled; VBA projects
(DOCM, XLSM, PPTM) are binary containers that this build does not open. The package is rewritten into a new file and
swapped in atomically, then the caller validates it like any other working copy.

Because the macro parts then differ from the original's, `WorkCopies.save_back` refuses to replace the original
(ADDENDUM-001 section 4); the edited document can only be written with Save As.
"""

import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

SUFFIXES = (".odt", ".ods", ".odp")
MAX_SOURCE_CHARS = 200_000
MAX_PART_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 2000
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,30}")
_MODULE_PART = re.compile(r"Basic/([A-Za-z_][A-Za-z0-9_]{0,30})/([A-Za-z_][A-Za-z0-9_]{0,30})\.xml")
_SCRIPT = "http://openoffice.org/2000/script"
_LIBRARY = "http://openoffice.org/2000/library"
_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
_DOCTYPE = re.compile(rb"<!DOCTYPE[^\[>]{0,300}>")
_HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n'
_DOC = '<!DOCTYPE {root} PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "{dtd}">\n'


class MacroSourceError(Exception):
    """Carries only a fixed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _open(path: Path) -> zipfile.ZipFile:
    if path.suffix.lower() not in SUFFIXES:
        raise MacroSourceError("macro_source_unsupported")
    try:
        archive = zipfile.ZipFile(path)
        infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as error:
        raise MacroSourceError("macro_source_unreadable") from error
    if len(infos) > MAX_ENTRIES or sum(info.file_size for info in infos) > MAX_PACKAGE_BYTES:
        archive.close()
        raise MacroSourceError("macro_source_too_large")
    return archive


def _part(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > MAX_PART_BYTES:
        raise MacroSourceError("macro_source_too_large")
    return archive.read(info)


def _parse(data: bytes) -> ET.Element:
    """LibreOffice's fixed doctype is removed first; any other declaration of entities is refused."""
    stripped = _DOCTYPE.sub(b"", data, count=1)
    if b"<!DOCTYPE" in stripped or b"<!ENTITY" in stripped:
        raise MacroSourceError("macro_source_unreadable")
    try:
        return ET.fromstring(stripped)  # noqa: S314 - no DTD or entity declarations remain
    except ET.ParseError as error:
        raise MacroSourceError("macro_source_unreadable") from error


def list_modules(path: Path) -> list[tuple[str, str]]:
    with _open(path) as archive:
        found = (_MODULE_PART.fullmatch(name) for name in archive.namelist())
        return sorted((match[1], match[2]) for match in found if match)


def read_module(path: Path, library: str, module: str) -> str:
    if (library, module) not in list_modules(path):
        raise MacroSourceError("macro_module_unknown")
    with _open(path) as archive:
        return _parse(_part(archive, f"Basic/{library}/{module}.xml")).text or ""


def _module_xml(module: str, source: str) -> bytes:
    return (
        _HEADER + _DOC.format(root="script:module", dtd="module.dtd")
        + f'<script:module xmlns:script="{_SCRIPT}" script:name={quoteattr(module)} script:language="StarBasic">'
        + escape(source, {"\r": "&#13;"}) + "</script:module>"
    ).encode("utf-8")


def _library_index(library: str, modules: list[str]) -> bytes:
    elements = "".join(f" <library:element library:name={quoteattr(name)}/>\n" for name in modules)
    return (
        _HEADER + _DOC.format(root="library:library", dtd="library.dtd")
        + f'<library:library xmlns:library="{_LIBRARY}" library:name={quoteattr(library)} '
        + 'library:readonly="false" library:passwordprotected="false">\n' + elements + "</library:library>"
    ).encode("utf-8")


def _container_index(libraries: list[str]) -> bytes:
    elements = "".join(
        f' <library:library library:name={quoteattr(name)} library:link="false"/>\n' for name in libraries
    )
    return (
        _HEADER + _DOC.format(root="library:libraries", dtd="libraries.dtd")
        + f'<library:libraries xmlns:library="{_LIBRARY}" xmlns:xlink="http://www.w3.org/1999/xlink">\n'
        + elements + "</library:libraries>"
    ).encode("utf-8")


def _manifest_with(data: bytes, paths: list[str]) -> bytes:
    """Adds manifest entries as text, so the rest of the manifest stays byte for byte as LibreOffice wrote it."""
    text = data.decode("utf-8")
    entries = "".join(
        f' <manifest:file-entry manifest:full-path={quoteattr(path)} manifest:media-type="'
        + ("" if path.endswith("/") else "text/xml") + '"/>\n'
        for path in paths if f"manifest:full-path={quoteattr(path)}" not in text
    )
    closing = "</manifest:manifest>"
    if closing not in text or _MANIFEST not in text:
        raise MacroSourceError("macro_source_unreadable")
    return text.replace(closing, entries + closing).encode("utf-8")


def write_module(path: Path, library: str, module: str, source: str, *, create: bool) -> None:
    """Replaces one module's text, or adds a module. Raises MacroSourceError; on any error the file is unchanged."""
    if not NAME.fullmatch(library) or not NAME.fullmatch(module):
        raise MacroSourceError("macro_name_invalid")
    if len(source) > MAX_SOURCE_CHARS:
        raise MacroSourceError("macro_source_too_large")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in source):
        raise MacroSourceError("macro_source_invalid")
    existing = list_modules(path)
    present = {(lib.lower(), mod.lower()) for lib, mod in existing}
    if create and (library.lower(), module.lower()) in present:
        raise MacroSourceError("macro_module_exists")
    if not create and (library, module) not in existing:
        raise MacroSourceError("macro_module_unknown")
    try:
        encoded = _module_xml(module, source)
    except UnicodeEncodeError as error:
        raise MacroSourceError("macro_source_invalid") from error

    changes: dict[str, bytes] = {f"Basic/{library}/{module}.xml": encoded}
    with _open(path) as archive:
        names = set(archive.namelist())
        if create:
            modules = [mod for lib, mod in existing if lib == library] + [module]
            libraries = sorted({lib for lib, _ in existing} | {library})
            changes[f"Basic/{library}/script-lb.xml"] = _library_index(library, modules)
            changes["Basic/script-lc.xml"] = _container_index(libraries)
            changes["META-INF/manifest.xml"] = _manifest_with(
                _part(archive, "META-INF/manifest.xml"),
                ["Basic/", f"Basic/{library}/", f"Basic/{library}/{module}.xml",
                 f"Basic/{library}/script-lb.xml", "Basic/script-lc.xml"],
            )
        descriptor, temporary_name = tempfile.mkstemp(prefix=".macro-", suffix=path.suffix, dir=path.parent)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with zipfile.ZipFile(temporary, "w") as output:
                # The original order is kept: an ODF package must begin with its uncompressed `mimetype`.
                for info in archive.infolist():
                    data = changes.get(info.filename)
                    output.writestr(info, archive.read(info) if data is None else data)
                for name, data in changes.items():
                    if name not in names:
                        output.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        except (OSError, zipfile.BadZipFile) as error:
            temporary.unlink(missing_ok=True)
            raise MacroSourceError("save_failed") from error
    try:
        temporary.replace(path)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise MacroSourceError("save_failed") from error
