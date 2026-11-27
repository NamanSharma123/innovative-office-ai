"""TEST ONLY. Runs under LibreOffice's Python to build synthetic fixtures and to open them.

Never packaged. It only touches files that the tests create.
"""

import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue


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
    # Rendering forces linked graphics to be needed.
    document.storeToURL(Path(params["pdf"]).as_uri(), (prop("FilterName", "writer_pdf_Export"),))
    time.sleep(params.get("settle", 3))
    document.close(True)
    return result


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


def main() -> int:
    request = json.loads(sys.stdin.readline())["params"]
    process = subprocess.Popen([  # noqa: S603 - test-created arguments
        request["soffice"], "-env:UserInstallation=" + request["profile_url"], "--headless", "--invisible",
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
        desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        if request["action"] == "read_settings":
            result = read_settings(context, request)
        else:
            actions = {"make_macro_document": make_macro_document, "open_document": open_document}
            result = actions[request["action"]](desktop, request)
        print(json.dumps({"result": result}), flush=True)
        return 0
    except Exception as error:
        print(json.dumps({"error": "fixture_" + type(error).__name__.lower()[:40]}), flush=True)
        return 1
    finally:
        if desktop is not None:
            with contextlib.suppress(Exception):
                desktop.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    sys.exit(main())
