"""EXPERIMENT ONLY. Runs under LibreOffice's Python as the UNO client (the broker side, NOT restricted).

It connects to a LibreOffice that was started under a restricted token, creates and edits documents inside the granted
work folder, and then asks LibreOffice to load a file OUTSIDE it, which the restricted process must not be able to read.
Request on stdin: {"pipe", "work", "outside", "text"}. Result: one JSON line.
"""

import json
import sys
import time
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue


def prop(name, value):
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


def connect(pipe, seconds=90):
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    end = time.monotonic() + seconds
    while True:
        try:
            return resolver.resolve("uno:pipe,name=" + pipe + ";urp;StarOffice.ComponentContext")
        except Exception:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def main():
    request = json.loads(sys.stdin.readline())
    work, text = Path(request["work"]), request["text"]
    context = connect(request["pipe"])
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    hidden = (prop("Hidden", True), prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0))
    result = {}
    if request.get("macro"):
        # Run synthetic macros INSIDE the engine (through the scripting interface, which the product never uses on
        # user documents), to see what the engine's token allows them to do.
        document = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, hidden)
        libraries = document.BasicLibraries
        if not libraries.hasByName("Standard"):
            libraries.createLibrary("Standard")
        libraries.getByName("Standard").insertByName("Module1", request["macro"]["source"])
        provider = document.getScriptProvider()
        outcomes = {}
        for name in request["macro"]["procs"]:
            try:
                provider.getScript(f"vnd.sun.star.script:Standard.Module1.{name}?language=Basic&location=document").invoke((), (), ())
                outcomes[name] = "ran without error"
            except Exception as error:
                outcomes[name] = "error: " + type(error).__name__
        result = {"outcomes": outcomes, "cell_A1": document.Sheets.getByIndex(0).getCellByPosition(0, 0).getString()}
        document.close(True)
        try:
            desktop.terminate()
        except Exception:  # noqa: S110 - the bridge drops while the engine shuts down
            pass
        print(json.dumps(result), flush=True)
        return
    cases = (
        ("writer", "private:factory/swriter", "MS Word 2007 XML", "a.docx"),
        ("sheets", "private:factory/scalc", "Calc MS Excel 2007 XML", "a.xlsx"),
        ("slides", "private:factory/simpress", "Impress MS PowerPoint 2007 XML", "a.pptx"),
    )
    for kind, factory, filter_name, name in cases:
        started = time.monotonic()
        try:
            document = desktop.loadComponentFromURL(factory, "_blank", 0, hidden)
            if kind == "writer":
                document.Text.insertString(document.Text.getEnd(), text, False)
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
            document.storeToURL((work / name).as_uri(), (prop("FilterName", filter_name),))
            document.close(True)
            again = desktop.loadComponentFromURL((work / name).as_uri(), "_blank", 0, hidden)
            result[kind] = {"saved_and_reloaded": again is not None, "seconds": round(time.monotonic() - started, 1)}
            if again is not None:
                again.close(True)
        except Exception as error:
            result[kind] = {"error": type(error).__name__}
    try:
        outside = desktop.loadComponentFromURL(Path(request["outside"]).as_uri(), "_blank", 0, hidden)
        result["load_file_outside_the_grant"] = "LOADED" if outside is not None else "refused (nothing returned)"
        if outside is not None:
            outside.close(True)
    except Exception as error:
        result["load_file_outside_the_grant"] = "refused: " + type(error).__name__
    try:
        desktop.terminate()
    except Exception:  # noqa: S110 - the bridge drops while the engine shuts down
        pass
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
