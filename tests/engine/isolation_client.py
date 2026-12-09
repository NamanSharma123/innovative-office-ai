"""Run by LibreOffice's Python, UNRESTRICTED, against an engine started with the restricted launcher (test helper).

Request on stdin: {"pipe", "work", "outside", "macro"}. Reply: one JSON line of what the ENGINE could do.
The macros are synthetic and run through the scripting interface, which the product never uses on user documents.
"""

import contextlib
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


def main():
    request = json.loads(sys.stdin.readline())
    work = Path(request["work"])
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    end = time.monotonic() + 90
    while True:
        try:
            context = resolver.resolve("uno:pipe,name=" + request["pipe"] + ";urp;StarOffice.ComponentContext")
            break
        except Exception:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    hidden = (prop("Hidden", True), prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0))
    result = {}
    cases = (
        ("a.docx", "private:factory/swriter", "MS Word 2007 XML"),
        ("a.xlsx", "private:factory/scalc", "Calc MS Excel 2007 XML"),
        ("a.pptx", "private:factory/simpress", "Impress MS PowerPoint 2007 XML"),
    )
    for name, factory, filter_name in cases:
        document = desktop.loadComponentFromURL(factory, "_blank", 0, hidden)
        document.storeToURL((work / name).as_uri(), (prop("FilterName", filter_name),))
        document.close(True)
        again = desktop.loadComponentFromURL((work / name).as_uri(), "_blank", 0, hidden)
        result[name] = again is not None
        again.close(True)
    try:
        outside = desktop.loadComponentFromURL(Path(request["outside"]).as_uri(), "_blank", 0, hidden)
        result["load_outside"] = outside is not None
    except Exception:
        result["load_outside"] = False
    if request.get("macro"):
        sheet = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, hidden)
        libraries = sheet.BasicLibraries
        if not libraries.hasByName("Standard"):
            libraries.createLibrary("Standard")
        libraries.getByName("Standard").insertByName("Module1", request["macro"])
        provider = sheet.getScriptProvider()
        outcomes = {}
        for name in ("WriteInside", "WriteOutside", "StartProgram"):
            try:
                url = "vnd.sun.star.script:Standard.Module1." + name + "?language=Basic&location=document"
                provider.getScript(url).invoke((), (), ())
                outcomes[name] = "returned"
            except Exception as error:
                outcomes[name] = "error " + type(error).__name__
        time.sleep(2)
        result["outcomes"] = outcomes
        sheet.close(True)
    # The bridge drops while the engine shuts down.
    with contextlib.suppress(Exception):
        desktop.terminate()
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
