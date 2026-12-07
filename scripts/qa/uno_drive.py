"""Developer tool, never packaged. Runs under LibreOffice's Python: acts on an editor that documents_dev_mode.py
started with a private named pipe, standing in for a person typing, saving and closing in that window."""

import contextlib
import json
import sys
import time

import uno


def main() -> None:
    request = json.loads(sys.stdin.readline())
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    deadline = time.monotonic() + 90
    document = desktop = None
    while document is None:
        try:
            context = resolver.resolve("uno:pipe,name=" + request["pipe"] + ";urp;StarOffice.ComponentContext")
            desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
            components = desktop.getComponents().createEnumeration()
            while components.hasMoreElements():
                item = components.nextElement()
                url = item.getURL() if hasattr(item, "getURL") else ""
                if url and uno.fileUrlToSystemPath(url).endswith(request["name"]):
                    document = item
        except Exception:  # noqa: S110 - the editor is still starting
            pass
        if document is None:
            if time.monotonic() > deadline:
                raise SystemExit("the editor did not show the document")
            time.sleep(0.5)
    text = request.get("text")
    if text:
        if document.supportsService("com.sun.star.text.TextDocument"):
            end = document.Text.getEnd()
            document.Text.insertControlCharacter(end, 0, False)
            document.Text.insertString(document.Text.getEnd(), text, False)
        elif document.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
            sheet = document.Sheets.getByIndex(0)
            row = 0
            while sheet.getCellByPosition(0, row).getString():
                row += 1
            sheet.getCellByPosition(0, row).setString(text)
        else:
            page = document.DrawPages.getByIndex(0)
            shape = document.createInstance("com.sun.star.drawing.TextShape")
            page.add(shape)
            size = uno.createUnoStruct("com.sun.star.awt.Size")
            size.Width, size.Height = 12000, 2000
            shape.setSize(size)
            shape.setString(text)
    if request["action"] == "save_close":
        document.store()
        document.close(True)
        # The bridge drops while LibreOffice exits.
        with contextlib.suppress(Exception):
            desktop.terminate()
    print(json.dumps({"modified": request["action"] == "leave" and bool(document.isModified())}))


main()
