"""TEST ONLY. Runs under LibreOffice's Python to build synthetic fixtures and to open them.

Never packaged. It only touches files that the tests create.
"""

import contextlib
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue

CONTEXT = None


def prop(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


MACRO = '''Sub OnOpen
  Dim handle As Integer
  handle = FreeFile
  Open "{marker}" For Output As #handle
  Print #handle, "macro ran"
  Close #handle
End Sub
'''


def make_macro_document(desktop, params):
    document = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, (prop("Hidden", True),))
    libraries = document.BasicLibraries
    if not libraries.hasByName("Standard"):
        libraries.createLibrary("Standard")
    libraries.getByName("Standard").insertByName("Module1", MACRO.format(marker=params["marker_url"]))
    binding = (
        prop("EventType", "Script"),
        prop("Script", "vnd.sun.star.script:Standard.Module1.OnOpen?language=Basic&location=document"),
    )
    value = uno.Any("[]com.sun.star.beans.PropertyValue", binding)
    for event in params.get("events", ["OnLoad"]):
        uno.invoke(document.Events, "replaceByName", (event, value))
    document.storeToURL(Path(params["path"]).as_uri(), (prop("FilterName", "writer8"),))
    document.close(True)
    return {}


def open_document(desktop, params):
    """Opens with the given macro mode (None: as the profile configures), renders it, and reads its text."""
    options = [prop("Hidden", params.get("hidden", True))]
    if params.get("macro_mode") is not None:
        options.append(prop("MacroExecutionMode", params["macro_mode"]))
    if params.get("update_mode") is not None:
        options.append(prop("UpdateDocMode", params["update_mode"]))
    document = desktop.loadComponentFromURL(Path(params["path"]).as_uri(), "_blank", 0, tuple(options))
    if document is None:
        return {"opened": False}
    result = {"opened": True}
    if hasattr(document, "Text"):
        result["text"] = document.Text.getString()
    if hasattr(document, "calculateAll"):
        document.calculateAll()
    if params.get("update_links") and hasattr(document, "updateLinks"):
        # An explicit request to refresh links, which the product never makes. A control needs it where the
        # engine does not refresh links on load by itself.
        document.updateLinks()
    # Rendering forces linked graphics to be needed. Each application has its own export filter.
    export = params.get("pdf_filter", "writer_pdf_Export")
    try:
        document.storeToURL(Path(params["pdf"]).as_uri(), (prop("FilterName", export),))
        result["rendered"] = True
    except Exception:
        result["rendered"] = False
    time.sleep(params.get("settle", 3))
    document.close(True)
    return result


def _load(desktop, path, visible):
    # A headless engine must load hidden: without this soffice.bin builds a window it cannot have and crashes,
    # often for documents with Devanagari text. The caller sees only "Binary URP bridge disposed".
    hidden = () if visible else (prop("Hidden", True),)
    options = (prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0), *hidden)
    document = desktop.loadComponentFromURL(Path(path).as_uri(), "_blank", 0, options)
    if document is None:
        raise RuntimeError("not opened")
    return document


def _edit(document, kind, text):
    if kind == "writer":
        body = document.Text
        body.insertString(body.getEnd(), text, False)
    elif kind == "sheets":
        sheet = document.Sheets.getByIndex(0)
        sheet.getCellByPosition(0, 0).setValue(2)
        sheet.getCellByPosition(0, 1).setValue(3)
        sheet.getCellByPosition(0, 2).setFormula("=SUM(A1:A2)*7")
        sheet.getCellByPosition(1, 0).setString(text)
    else:
        from com.sun.star.awt import Point, Size

        shape = document.createInstance("com.sun.star.drawing.TextShape")
        shape.setPosition(Point(2000, 2000))
        shape.setSize(Size(20000, 3000))
        document.DrawPages.getByIndex(0).add(shape)
        shape.setString(text)


def _read(document, kind):
    if kind == "writer":
        return {"text": document.Text.getString()}
    if kind == "sheets":
        sheet = document.Sheets.getByIndex(0)
        total = sheet.getCellByPosition(0, 2)
        return {"text": sheet.getCellByPosition(1, 0).getString(), "formula": total.getFormula(),
                "value": total.getValue()}
    page = document.DrawPages.getByIndex(0)
    texts = [page.getByIndex(i).getString() for i in range(page.getCount()) if hasattr(page.getByIndex(i), "getString")]
    return {"text": "".join(texts)}


def edit_save_reopen(desktop, params):
    """In a visible LibreOffice: open, edit, save in place, close, reopen, read, then change a value again."""
    import traceback

    steps = []
    try:
        return _edit_save_reopen(desktop, params, steps)
    except Exception:
        # Which step met a disposed document is what the flaky failure needs; the worker reports only the error name.
        trace = "\n".join(steps) + "\n" + traceback.format_exc()
        Path(params["path"]).with_suffix(".trace").write_text(trace, encoding="utf-8")
        raise


def _edit_save_reopen(desktop, params, steps):
    kind = params["kind"]
    steps.append("load")
    document = _load(desktop, params["path"], params.get("visible", False))
    steps.append("window visible")
    visible = bool(document.getCurrentController().getFrame().getContainerWindow().isVisible())
    steps.append("edit")
    _edit(document, kind, params["text"])
    steps.append("modified?")
    modified = bool(document.isModified())
    steps.append("store")
    document.store()
    saved = not document.isModified()
    steps.append("close")
    document.close(True)
    steps.append("reload")
    reopened = _load(desktop, params["path"], params.get("visible", False))
    steps.append("read")
    result = {"visible": visible, "was_modified": modified, "saved": saved, **_read(reopened, kind)}
    if kind == "sheets":
        # The saved formula is live, not a stored number.
        steps.append("recalculate")
        reopened.Sheets.getByIndex(0).getCellByPosition(0, 0).setValue(10)
        result["recalculated"] = reopened.Sheets.getByIndex(0).getCellByPosition(0, 2).getValue()
    steps.append("close again")
    # Measured: closing a visible document right after it was loaded ends LibreOffice in the middle of close() in about
    # one run in four (DisposedException, or a stray .~lock file); after two seconds, 18 of 18 runs were clean.
    time.sleep(2.0)
    reopened.close(True)
    return result


def make_odf_documents(desktop, params):
    """Real LibreOffice-written ODT, ODS and ODP (Hindi text, a formula, a hyperlink) for validator tests."""
    folder = Path(params["folder"])
    hindi = params["text"]
    document = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, (prop("Hidden", True),))
    document.Text.insertString(document.Text.getEnd(), hindi, False)
    document.storeToURL((folder / "real.odt").as_uri(), (prop("FilterName", "writer8"),))
    document.close(True)
    document = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, (prop("Hidden", True),))
    sheet = document.Sheets.getByIndex(0)
    sheet.getCellByPosition(0, 0).setValue(2)
    sheet.getCellByPosition(0, 1).setFormula("=SUM(A1:A1)*7")
    sheet.getCellByPosition(1, 0).setString(hindi)
    document.storeToURL((folder / "real.ods").as_uri(), (prop("FilterName", "calc8"),))
    document.close(True)
    document = desktop.loadComponentFromURL("private:factory/simpress", "_blank", 0, (prop("Hidden", True),))
    document.storeToURL((folder / "real.odp").as_uri(), (prop("FilterName", "impress8"),))
    document.close(True)
    return {}


VBA_MODULE = """Option VBASupport 1
Sub AutoSum()
  Dim total As Double
  total = 0
  Dim i As Integer
  For i = 1 To 5
    total = total + i * 2
  Next i
  ThisComponent.Sheets(0).getCellByPosition(0, 0).Value = total
End Sub
"""
BASIC_MODULE = """Sub Hello
  Dim marker As String
  marker = "synthetic macro"
End Sub
"""


def make_macro_formats(desktop, params):
    """Real LibreOffice-written macro-bearing documents, each carrying one Basic or VBA-style module.

    Synthetic, harmless modules (arithmetic and a string). Which filters keep the module is what is being measured.
    """
    folder = Path(params["folder"])
    result = {}
    cases = (
        ("xlsm", "private:factory/scalc", "Calc MS Excel 2007 VBA XML", VBA_MODULE),
        ("docm", "private:factory/swriter", "MS Word 2007 XML VBA", BASIC_MODULE),
        ("pptm", "private:factory/simpress", "Impress MS PowerPoint 2007 XML VBA", BASIC_MODULE),
        ("ods", "private:factory/scalc", "calc8", BASIC_MODULE),
        ("odt", "private:factory/swriter", "writer8", BASIC_MODULE),
        ("odp", "private:factory/simpress", "impress8", BASIC_MODULE),
    )
    for suffix, factory, filter_name, source in cases:
        try:
            document = desktop.loadComponentFromURL(factory, "_blank", 0, (prop("Hidden", True),))
            libraries = document.BasicLibraries
            if not libraries.hasByName("Standard"):
                libraries.createLibrary("Standard")
            libraries.getByName("Standard").insertByName("Module1", source)
            target = folder / f"macro.{suffix}"
            document.storeToURL(target.as_uri(), (prop("FilterName", filter_name),))
            document.close(True)
            result[suffix] = "stored"
        except Exception as error:
            result[suffix] = "failed: " + type(error).__name__ + str(error)[:80]
    return result


def read_modules(desktop, params):
    """What LibreOffice itself finds in a document's Basic libraries. Loaded hidden with execution off; reads only."""
    document = desktop.loadComponentFromURL(
        Path(params["path"]).as_uri(), "_blank", 0, (prop("Hidden", True), prop("MacroExecutionMode", 0))
    )
    try:
        libraries = document.BasicLibraries
        libraries.loadLibrary("Standard")
        library = libraries.getByName("Standard")
        return {name: library.getByName(name) for name in library.getElementNames()}
    finally:
        document.close(True)


def make_corpus(desktop, params):
    """Documents with tables, an image, formulas, a chart and Hindi, written by LibreOffice in ODF and OOXML.

    Used to measure what the validator accepts and refuses. Each piece is added in its own guard so that one
    unsupported call does not hide the others; what could not be built is reported.
    """
    folder = Path(params["folder"])
    picture = Path(params["picture"]).as_uri()
    hindi = params["text"]
    report = {}
    hidden = (prop("Hidden", True),)

    def store(document, name, filter_name):
        document.storeToURL((folder / name).as_uri(), (prop("FilterName", filter_name),))

    # Writer: text, a table, an image
    document = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, hidden)
    text = document.Text
    text.insertString(text.getEnd(), hindi, False)
    try:
        table = document.createInstance("com.sun.star.text.TextTable")
        table.initialize(2, 2)
        text.insertTextContent(text.getEnd(), table, False)
        table.getCellByName("A1").setString("A1 " + hindi)
        table.getCellByName("B2").setValue(42)
        report["writer table"] = "built"
    except Exception as error:
        report["writer table"] = "not built: " + type(error).__name__
    try:
        image = document.createInstance("com.sun.star.text.GraphicObject")
        image.GraphicURL = picture
        image.AnchorType = 1
        text.insertTextContent(text.getEnd(), image, False)
        report["writer image"] = "built"
    except Exception as error:
        report["writer image"] = "not built: " + type(error).__name__
    store(document, "corpus.odt", "writer8")
    store(document, "corpus-lo.docx", "MS Word 2007 XML")
    document.close(True)

    # Calc: values, formulas, a chart
    document = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, hidden)
    sheet = document.Sheets.getByIndex(0)
    for row in range(5):
        sheet.getCellByPosition(0, row).setValue(row + 1)
        sheet.getCellByPosition(1, row).setFormula(f"=A{row + 1}*2")
    sheet.getCellByPosition(2, 0).setString(hindi)
    sheet.getCellByPosition(3, 0).setFormula("=SUM(B1:B5)")
    try:
        address = uno.createUnoStruct("com.sun.star.table.CellRangeAddress")
        address.Sheet, address.StartColumn, address.StartRow, address.EndColumn, address.EndRow = 0, 0, 0, 1, 4
        rect = uno.createUnoStruct("com.sun.star.awt.Rectangle")
        rect.X, rect.Y, rect.Width, rect.Height = 6000, 1000, 9000, 6000
        sheet.getCharts().addNewByName("Chart1", rect, (address,), True, True)
        report["calc chart"] = "built"
    except Exception as error:
        report["calc chart"] = "not built: " + type(error).__name__
    store(document, "corpus.ods", "calc8")
    store(document, "corpus-lo.xlsx", "Calc MS Excel 2007 XML")
    document.close(True)

    # Impress: a text shape and an image
    document = desktop.loadComponentFromURL("private:factory/simpress", "_blank", 0, hidden)
    page = document.DrawPages.getByIndex(0)
    try:
        from com.sun.star.awt import Point, Size

        shape = document.createInstance("com.sun.star.drawing.TextShape")
        shape.setPosition(Point(2000, 2000))
        shape.setSize(Size(12000, 3000))
        page.add(shape)
        shape.setString(hindi)
        image = document.createInstance("com.sun.star.drawing.GraphicObjectShape")
        image.GraphicURL = picture
        image.setPosition(Point(2000, 7000))
        image.setSize(Size(3000, 3000))
        page.add(image)
        report["impress shapes"] = "built"
    except Exception as error:
        report["impress shapes"] = "not built: " + type(error).__name__
    store(document, "corpus.odp", "impress8")
    store(document, "corpus-lo.pptx", "Impress MS PowerPoint 2007 XML")
    document.close(True)
    return report


def run_basic(desktop, params):
    """EXPERIMENT ONLY. Builds a Calc document with the given Basic source and runs the named procedures.

    Uses the scripting interface, which ignores macro security: the product never does this to user documents.
    Returns, per procedure, "ok" or the error type, and the values of cells A1:A5 afterwards.
    """
    document = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, (prop("Hidden", True),))
    libraries = document.BasicLibraries
    if not libraries.hasByName("Standard"):
        libraries.createLibrary("Standard")
    libraries.getByName("Standard").insertByName("Module1", params["source"])
    provider = document.getScriptProvider()
    outcomes = {}
    for name in params["procs"]:
        try:
            script = provider.getScript(f"vnd.sun.star.script:Standard.Module1.{name}?language=Basic&location=document")
            script.invoke((), (), ())
            outcomes[name] = "ok"
        except Exception as error:
            outcomes[name] = "error: " + type(error).__name__ + " " + str(error).replace(chr(10), " ")[:100]
    sheet = document.Sheets.getByIndex(0)
    cells = [sheet.getCellByPosition(0, row) for row in range(5)]
    values = [cell.getString() for cell in cells]
    extra = {}
    try:
        extra["A1_color"] = cells[0].CellBackColor
        extra["A1_bold"] = cells[0].CharWeight
    except Exception:  # noqa: S110 - optional extra detail; the measurement does not depend on it
        pass
    # A module that does not compile "runs" without effect and reports no error, so "ok" alone proves nothing: each
    # measurement writes a sentinel into B1 as its last step, and only a sentinel proves that the code ran.
    sentinel = sheet.getCellByPosition(1, 0).getString()
    document.close(True)
    return {"outcomes": outcomes, "cells": values, "extra": extra, "sentinel": sentinel}


def calc_formulas(desktop, params):
    """Loads a workbook, recalculates, and reads the cells asked for. Also sets formulas through the API (which takes
    the semicolon form) and reads those. Reports value, text and error code, so a wrong formula cannot pass silently."""
    document = _load(desktop, params["path"], False)
    document.calculateAll()
    sheet = document.Sheets.getByIndex(0)

    def read(reference):
        cell = sheet.getCellRangeByName(reference)
        return {"ref": reference, "formula": cell.getFormula(), "value": cell.getValue(), "text": cell.getString(),
                "error": cell.getError()}

    workbook = [read(reference) for reference in params.get("cells", [])]
    api = []
    for reference, formula in params.get("api", []):
        sheet.getCellRangeByName(reference).setFormula(formula)
        document.calculateAll()
        api.append(read(reference))
    document.close(True)
    return {"workbook": workbook, "api": api}


def edit_and_wait(desktop, params):
    """Visible window: edit the document WITHOUT saving, then wait so that AutoRecovery can write its copy."""
    document = _load(desktop, params["path"], params.get("visible", False))
    _edit(document, params["kind"], params["text"])
    if params.get("force_autosave"):
        # AutoRecovery's own command; the timer does not fire without real user activity.
        recovery = CONTEXT.ServiceManager.createInstanceWithContext("com.sun.star.frame.AutoRecovery", CONTEXT)
        url = uno.createUnoStruct("com.sun.star.util.URL")
        url.Complete = "vnd.sun.star.autorecovery:/doAutoSave"
        recovery.dispatch(url, (prop("DispatchAsynchron", False), prop("EntryID", -1)))
    time.sleep(params["wait"])
    return {"modified": bool(document.isModified())}


def read_settings(context, params):
    """The values the running engine actually uses, read through its configuration service."""
    provider = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.configuration.ConfigurationProvider", context
    )
    values = []
    for path, name in params["keys"]:
        try:
            access = provider.createInstanceWithArguments(
                "com.sun.star.configuration.ConfigurationAccess", (prop("nodepath", path),)
            )
            value = access.getByName(name)
            values.append(str(value).lower() if isinstance(value, bool) else str(value))
        except Exception as error:
            values.append("unreadable:" + type(error).__name__)
    return {"values": values}


def trust_folder(profile_url, folder):
    """TEST ONLY: marks a folder as trusted in this throwaway profile, before the engine starts."""
    registry = Path(uno.fileUrlToSystemPath(profile_url)) / "user" / "registrymodifications.xcu"
    item = (
        '<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="SecureURL" oor:op="fuse">'
        "<value><it>" + Path(folder).as_uri() + "</it></value></prop></item>"
    )
    text = registry.read_text(encoding="utf-8").replace("</oor:items>", item + "</oor:items>")
    registry.write_text(text, encoding="utf-8")


def main() -> int:
    request = json.loads(sys.stdin.readline())["params"]
    if request.get("trusted"):
        trust_folder(request["profile_url"], request["trusted"])
    mode = [] if request.get("visible") else ["--headless", "--invisible"]
    process = subprocess.Popen([  # noqa: S603 - test-created arguments
        request["soffice"], "-env:UserInstallation=" + request["profile_url"], *mode,
        "--nologo", "--nodefault", "--norestore", "--nolockcheck", "--accept=pipe,name=" + request["pipe"] + ";urp;",
    ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    desktop = None
    try:
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        deadline = time.monotonic() + 90
        while True:
            try:
                context = resolver.resolve("uno:pipe,name=" + request["pipe"] + ";urp;StarOffice.ComponentContext")
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        global CONTEXT
        CONTEXT = context
        desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        if request["action"] == "read_settings":
            result = read_settings(context, request)
        else:
            actions = {
                "read_modules": read_modules,
                "make_macro_document": make_macro_document,
                "open_document": open_document,
                "edit_save_reopen": edit_save_reopen,
                "make_odf_documents": make_odf_documents,
                "edit_and_wait": edit_and_wait,
                "make_macro_formats": make_macro_formats,
                "run_basic": run_basic,
                "make_corpus": make_corpus,
                "calc_formulas": calc_formulas,
            }
            result = actions[request["action"]](desktop, request)
        print(json.dumps({"result": result}), flush=True)
        return 0
    except Exception as error:
        # The runner reports a code only, so keep where it failed and whether LibreOffice was still running.
        time.sleep(1)
        detail = "engine exit code: " + str(process.poll()) + chr(10) + traceback.format_exc()
        Path("fixture-error.txt").write_text(detail, encoding="utf-8")
        # The runner accepts only [a-z0-9_] codes. The end of a UNO exception name is the telling part.
        name = "".join(c if c.isalnum() else "_" for c in type(error).__name__.lower())
        print(json.dumps({"error": "fixture_" + name[-40:]}), flush=True)
        return 1
    finally:
        if request.get("crash"):
            # A crash, not a shutdown: the whole process tree is ended without any chance to save or clean up.
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)  # noqa: S603, S607
            desktop = None
        if desktop is not None:
            with contextlib.suppress(Exception):
                desktop.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    sys.exit(main())
