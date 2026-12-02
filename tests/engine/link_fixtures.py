"""TEST ONLY. Synthetic spreadsheet and presentation files that refer to a remote address.

Every file is built from nothing here; none contains user data. `url` is always a loopback test endpoint.
"""

import base64
import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import docx
import openpyxl
from openpyxl.drawing.image import Image as SheetImage
from pptx import Presentation
from pptx.util import Inches

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWMjWwAAAABJRU5ErkJggg=="
)
_NS = " ".join(
    f'xmlns:{prefix}="urn:oasis:names:tc:opendocument:xmlns:{name}:1.0"'
    for prefix, name in (
        ("office", "office"), ("table", "table"), ("text", "text"), ("draw", "drawing"),
        ("svg", "svg-compatible"), ("presentation", "presentation"), ("style", "style"), ("fo", "xsl-fo-compatible"),
    )
) + ' xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2"'


def _odf(path: Path, mimetype: str, body: str) -> Path:
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {_NS} office:version="1.3">'
        f"<office:body>{body}</office:body></office:document-content>"
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
        'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
        f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mimetype}"/>'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'
    )
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("mimetype", mimetype, compress_type=zipfile.ZIP_STORED)
        package.writestr("content.xml", content)
        package.writestr("META-INF/manifest.xml", manifest)
    return path


def _ods(path: Path, tables: str) -> Path:
    return _odf(path, "application/vnd.oasis.opendocument.spreadsheet",
                f"<office:spreadsheet>{tables}</office:spreadsheet>")


def _xlink(url: str) -> str:
    return f'xlink:href="{url}" xlink:type="simple"'


def ods_image(work: Path, url: str) -> Path:
    """A linked (not embedded) picture on a sheet."""
    return _ods(work / "image.ods", (
        '<table:table table:name="Sheet1"><table:shapes>'
        '<draw:frame draw:name="r" svg:x="1cm" svg:y="1cm" svg:width="3cm" svg:height="3cm">'
        f'<draw:image {_xlink(url + ".png")} xlink:show="embed" xlink:actuate="onLoad"/></draw:frame>'
        "</table:shapes><table:table-column/><table:table-row><table:table-cell office:value-type=\"string\">"
        "<text:p>x</text:p></table:table-cell></table:table-row></table:table>"
    ))


def ods_linked_sheet(work: Path, url: str) -> Path:
    """A sheet whose contents come from another document (Sheet > Insert Sheet from File, linked)."""
    return _ods(work / "linked-sheet.ods", (
        '<table:table table:name="Sheet1">'
        f'<table:table-source {_xlink(url + ".ods")} table:table-name="Sheet1" table:mode="copy-all"/>'
        "<table:table-column/><table:table-row><table:table-cell/></table:table-row></table:table>"
    ))


def ods_linked_range(work: Path, url: str) -> Path:
    """A linked data range with a refresh interval (Sheet > Link to External Data)."""
    return _ods(work / "linked-range.ods", (
        '<table:table table:name="Sheet1"><table:table-column/><table:table-row><table:table-cell>'
        f'<table:cell-range-source {_xlink(url + ".csv")} table:name="CSV_all" '
        'table:filter-name="Text - txt - csv (StarCalc)" table:filter-options="44,34,76,1" '
        'table:last-column-spanned="1" table:last-row-spanned="1" table:refresh-delay="PT1S"/>'
        "</table:table-cell></table:table-row></table:table>"
    ))


def _ods_formula(path: Path, formula: str) -> Path:
    return _ods(path, (
        '<table:table table:name="Sheet1"><table:table-column/><table:table-row>'
        f'<table:table-cell table:formula="{formula}"/></table:table-row></table:table>'
    ))


def ods_external_reference(work: Path, url: str) -> Path:
    return _ods_formula(work / "external-ref.ods", f"of:=['{url}.ods'#$Sheet1.A1]")


def ods_webservice(work: Path, url: str) -> Path:
    return _ods_formula(work / "webservice.ods", f"of:=COM.MICROSOFT.WEBSERVICE(&quot;{url}.txt&quot;)")


def xlsx_webservice(work: Path, url: str) -> Path:
    path = work / "webservice.xlsx"
    book = openpyxl.Workbook()
    book.worksheets[0]["A1"] = f'=_xlfn.WEBSERVICE("{url}.txt")'
    book.save(path)
    return path


def _rewrite(source: bytes, target: Path, change: Callable[[str, bytes], bytes | None],
             extra: dict[str, str] | None = None) -> Path:
    """Copies a package, changing parts. A part for which `change` returns None is dropped."""
    with zipfile.ZipFile(io.BytesIO(source)) as old, zipfile.ZipFile(target, "w") as new:
        for item in old.infolist():
            data = change(item.filename, old.read(item.filename))
            if data is not None:
                new.writestr(item.filename, data)
        for name, text in (extra or {}).items():
            new.writestr(name, text)
    return target


def _external_relationship(xml: str, attribute_start: str, url: str) -> str:
    start = xml.index(attribute_start)
    end = xml.index('"', start + len('Target="'))
    return xml[:start] + f'Target="{url}" TargetMode="External' + xml[end:]


def xlsx_image(work: Path, url: str) -> Path:
    picture = work / "pixel.png"
    picture.write_bytes(PNG)
    book = openpyxl.Workbook()
    book.worksheets[0].add_image(SheetImage(str(picture)), "B2")
    stream = io.BytesIO()
    book.save(stream)

    def change(name: str, data: bytes) -> bytes | None:
        if name.startswith("xl/media/"):
            return None
        if name == "xl/drawings/_rels/drawing1.xml.rels":
            text = data.decode()
            start = text.index('Target="/xl/media/' if 'Target="/xl/media/' in text else 'Target="../media/')
            return _external_relationship(text, text[start:start + 16], url + ".png").encode()
        if name == "xl/drawings/drawing1.xml":
            return data.decode().replace("r:embed=", "r:link=").encode()
        return data

    return _rewrite(stream.getvalue(), work / "image.xlsx", change)


def xlsx_external_reference(work: Path, url: str) -> Path:
    """An external workbook reference: externalLink part with an External relationship and a cached value."""
    book = openpyxl.Workbook()
    book.worksheets[0]["A1"] = "=[1]Sheet1!A1"
    stream = io.BytesIO()
    book.save(stream)
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    link = (
        f'<?xml version="1.0" encoding="UTF-8"?><externalLink xmlns="{main}"><externalBook xmlns:r="{rel}" '
        'r:id="rId1"><sheetNames><sheetName val="Sheet1"/></sheetNames><sheetDataSet><sheetData sheetId="0">'
        '<row r="1"><cell r="A1"><v>7</v></cell></row></sheetData></sheetDataSet></externalBook></externalLink>'
    )
    link_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/externalLinkPath" Target="{url}.xlsx" TargetMode="External"/>'
        "</Relationships>"
    )

    def change(name: str, data: bytes) -> bytes:
        text = data.decode("utf-8", "surrogateescape")
        if name == "[Content_Types].xml":
            text = text.replace("</Types>", (
                '<Override PartName="/xl/externalLinks/externalLink1.xml" ContentType="application/'
                'vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"/></Types>'
            ))
        elif name == "xl/_rels/workbook.xml.rels":
            text = text.replace("</Relationships>", (
                f'<Relationship Id="rId90" Type="{rel}/externalLink" Target="externalLinks/externalLink1.xml"/>'
                "</Relationships>"
            ))
        elif name == "xl/workbook.xml":
            reference = f'<externalReferences><externalReference xmlns:r="{rel}" r:id="rId90"/></externalReferences>'
            marker = "<definedNames" if "<definedNames" in text else "<calcPr"
            text = text.replace(marker, reference + marker, 1)
        return text.encode("utf-8", "surrogateescape")

    return _rewrite(stream.getvalue(), work / "external-ref.xlsx", change, {
        "xl/externalLinks/externalLink1.xml": link,
        "xl/externalLinks/_rels/externalLink1.xml.rels": link_rels,
    })


def pptx_image(work: Path, url: str) -> Path:
    picture = work / "pixel.png"
    picture.write_bytes(PNG)
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_picture(str(picture), Inches(1), Inches(1), Inches(2), Inches(2))
    stream = io.BytesIO()
    deck.save(stream)

    def change(name: str, data: bytes) -> bytes | None:
        if name.startswith("ppt/media/"):
            return None
        if name == "ppt/slides/_rels/slide1.xml.rels":
            return _external_relationship(data.decode(), 'Target="../media/', url + ".png").encode()
        if name == "ppt/slides/slide1.xml":
            return data.decode().replace("r:embed=", "r:link=").encode()
        return data

    return _rewrite(stream.getvalue(), work / "image.pptx", change)


def pptx_media(work: Path, url: str) -> Path:
    """A linked video on a slide: the media relationship points outside the package."""
    clip = work / "clip.mp4"
    clip.write_bytes(bytes(64))
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_movie(str(clip), Inches(1), Inches(1), Inches(4), Inches(3), mime_type="video/mp4")
    stream = io.BytesIO()
    deck.save(stream)

    def change(name: str, data: bytes) -> bytes | None:
        if name.startswith("ppt/media/") and name.endswith(".mp4"):
            return None
        if name == "ppt/slides/_rels/slide1.xml.rels":
            linked = f'Target="{url}.mp4" TargetMode="External"'
            return re.sub(r'Target="\.\./media/[^"]+\.mp4"', linked, data.decode()).encode()
        return data

    return _rewrite(stream.getvalue(), work / "media.pptx", change)


def _odp(path: Path, frame: str) -> Path:
    return _odf(path, "application/vnd.oasis.opendocument.presentation", (
        '<office:presentation><draw:page draw:name="p1">'
        '<draw:frame draw:name="r" svg:x="2cm" svg:y="2cm" svg:width="8cm" svg:height="6cm">'
        f"{frame}</draw:frame></draw:page></office:presentation>"
    ))


def odp_image(work: Path, url: str) -> Path:
    return _odp(work / "image.odp", f'<draw:image {_xlink(url + ".png")} xlink:show="embed" xlink:actuate="onLoad"/>')


def odp_media(work: Path, url: str) -> Path:
    """A linked video on a slide."""
    return _odp(work / "media.odp", (
        f'<draw:plugin {_xlink(url + ".mp4")} xlink:show="embed" xlink:actuate="onLoad" '
        'draw:mime-type="application/vnd.sun.star.media"/>'
    ))


def odp_object(work: Path, url: str) -> Path:
    """A linked embedded object (another document shown on a slide)."""
    return _odp(work / "object.odp", f'<draw:object {_xlink(url + ".ods")} xlink:show="embed" xlink:actuate="onLoad"/>')


def _docx_with(
    work: Path, name: str, change: Callable[[str, bytes], bytes | None], extra: dict[str, str] | None = None
) -> Path:
    document = docx.Document()
    document.add_paragraph("x")
    stream = io.BytesIO()
    document.save(stream)
    return _rewrite(stream.getvalue(), work / name, change, extra)


def docx_attached_template(work: Path, url: str) -> Path:
    """The document asks to load its template from a remote address."""
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def change(name: str, data: bytes) -> bytes:
        if name == "word/settings.xml":
            text = data.decode()
            tag = f'<w:attachedTemplate xmlns:r="{rel}" r:id="rId900"/>'
            return text.replace("</w:settings>", tag + "</w:settings>", 1).encode()
        return data

    rels = (
        '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        f'relationships"><Relationship Id="rId900" Type="{rel}/attachedTemplate" Target="{url}.dotx" '
        'TargetMode="External"/></Relationships>'
    )
    return _docx_with(work, "attached-template.docx", change, {"word/_rels/settings.xml.rels": rels})


def odt_section_source(work: Path, url: str) -> Path:
    """A text section whose contents are linked from another document."""
    return _odf(work / "section.odt", "application/vnd.oasis.opendocument.text", (
        '<office:text><text:section text:name="remote"><text:section-source '
        f'{_xlink(url + ".odt")} xlink:show="embed" text:filter-name="writer8"/>'
        "<text:p>x</text:p></text:section></office:text>"
    ))




def _complex_field(instruction: str, result: str = "<w:r><w:t>picture</w:t></w:r>") -> str:
    """A Word-style field: begin, instruction, separate, result, end (Word does not write simple INCLUDEPICTURE)."""
    return (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> {instruction} </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{result}<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )


def docx_includepicture_field(work: Path, url: str) -> Path:
    """INCLUDEPICTURE as Word writes it, with a text result."""
    field = _complex_field(rf'INCLUDEPICTURE "{url}.png" \d')

    def change(name: str, data: bytes) -> bytes:
        if name == "word/document.xml":
            return data.decode().replace("</w:body>", field + "</w:body>", 1).encode()
        return data

    return _docx_with(work, "includepicture-field.docx", change)


def docx_includetext_field(work: Path, url: str) -> Path:
    """INCLUDETEXT of a remote document."""
    field = _complex_field(f'INCLUDETEXT "{url}.docx"')

    def change(name: str, data: bytes) -> bytes:
        if name == "word/document.xml":
            return data.decode().replace("</w:body>", field + "</w:body>", 1).encode()
        return data

    return _docx_with(work, "includetext-field.docx", change)


def docx_vml_image_link(work: Path, url: str) -> Path:
    """A VML picture (legacy Word) whose image is an external relationship."""
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    picture = (
        '<w:p><w:r><w:pict xmlns:v="urn:schemas-microsoft-com:vml" xmlns:r="' + rel + '">'
        '<v:shape style="width:60pt;height:60pt" type="#_x0000_t75"><v:imagedata r:id="rId901"/></v:shape>'
        "</w:pict></w:r></w:p>"
    )

    def change(name: str, data: bytes) -> bytes:
        if name == "word/document.xml":
            return data.decode().replace("</w:body>", picture + "</w:body>", 1).encode()
        if name == "word/_rels/document.xml.rels":
            relationship = f'<Relationship Id="rId901" Type="{rel}/image" Target="{url}.png" TargetMode="External"/>'
            return data.decode().replace("</Relationships>", relationship + "</Relationships>").encode()
        return data

    return _docx_with(work, "vml-image-link.docx", change)


def docx_altchunk(work: Path, url: str) -> Path:
    """An altChunk whose content part is an external relationship."""
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    chunk = f'<w:altChunk xmlns:r="{rel}" r:id="rId902"/>'

    def change(name: str, data: bytes) -> bytes:
        if name == "word/document.xml":
            return data.decode().replace("</w:body>", chunk + "</w:body>", 1).encode()
        if name == "word/_rels/document.xml.rels":
            relationship = f'<Relationship Id="rId902" Type="{rel}/aFChunk" Target="{url}.html" TargetMode="External"/>'
            return data.decode().replace("</Relationships>", relationship + "</Relationships>").encode()
        return data

    return _docx_with(work, "altchunk.docx", change)


def docx_frame(work: Path, url: str) -> Path:
    """A frameset (web layout frame) pointing at a remote page, via the frame relationship."""
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    frameset = (
        f'<w:frameset xmlns:r="{rel}"><w:frame><w:sourceFileName r:id="rId903"/></w:frame></w:frameset>'
    )

    def change(name: str, data: bytes) -> bytes:
        if name == "word/webSettings.xml":
            return data
        if name == "word/document.xml":
            return data.decode().replace("</w:body>", "</w:body>", 1).encode()
        return data

    # A frameset lives in its own part linked from the document.
    return _docx_with(work, "frame.docx", change, {
        "word/frame1.xml": (
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"{frameset}</w:document>"
        ),
        "word/_rels/frame1.xml.rels": (
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId903" Type="{rel}/frame" Target="{url}.htm" TargetMode="External"/></Relationships>'
        ),
    })


FIXTURES: dict[str, tuple[str, Callable[[Path, str], Path]]] = {
    "docx-includepicture-field": ("writer", docx_includepicture_field),
    "docx-includetext-field": ("writer", docx_includetext_field),
    "docx-vml-image-link": ("writer", docx_vml_image_link),
    "docx-altchunk": ("writer", docx_altchunk),
    "docx-frame": ("writer", docx_frame),
    "docx-attached-template": ("writer", docx_attached_template),
    "odt-section-source": ("writer", odt_section_source),
    "xlsx-image": ("sheets", xlsx_image),
    "xlsx-external-reference": ("sheets", xlsx_external_reference),
    "xlsx-webservice": ("sheets", xlsx_webservice),
    "ods-image": ("sheets", ods_image),
    "ods-external-reference": ("sheets", ods_external_reference),
    "ods-linked-sheet": ("sheets", ods_linked_sheet),
    "ods-linked-range": ("sheets", ods_linked_range),
    "ods-webservice": ("sheets", ods_webservice),
    "pptx-image": ("slides", pptx_image),
    "pptx-media": ("slides", pptx_media),
    "odp-image": ("slides", odp_image),
    "odp-media": ("slides", odp_media),
    "odp-object": ("slides", odp_object),
}
