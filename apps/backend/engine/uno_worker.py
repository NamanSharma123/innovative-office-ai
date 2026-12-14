"""Runs under LibreOffice's own Python. Standard library and `uno` only.

Starts a headless soffice with a dedicated profile and a random named pipe (no TCP listener), then either creates
one document and reloads it to check that it opens, or exports one given document to PDF, and ends the engine.
Protocol as in jobs.worker_main. It loads no file other than the one it has just created or the validated copy the
parent put in its work folder.
"""

import contextlib
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

FILTERS = {
    "writer": ("private:factory/swriter", "MS Word 2007 XML", "com.sun.star.text.TextDocument"),
    "sheets": ("private:factory/scalc", "Calc MS Excel 2007 XML", "com.sun.star.sheet.SpreadsheetDocument"),
    "slides": (
        "private:factory/simpress",
        "Impress MS PowerPoint 2007 XML",
        "com.sun.star.presentation.PresentationDocument",
    ),
}
# PDF export of an existing document: by what LibreOffice says the loaded document is.
PDF_FILTERS = (
    ("com.sun.star.text.TextDocument", "writer_pdf_Export"),
    ("com.sun.star.sheet.SpreadsheetDocument", "calc_pdf_Export"),
    ("com.sun.star.presentation.PresentationDocument", "impress_pdf_Export"),
)
CONNECT_SECONDS = 90


def main() -> int:
    request = json.loads(sys.stdin.readline())
    channel = sys.stdout

    def send(message: dict[str, Any]) -> None:
        channel.write(json.dumps(message) + "\n")
        channel.flush()

    try:
        send({"result": run(request["params"], send)})
    except Failure as failure:
        send({"error": str(failure)})
        return 1
    except Exception:
        # UNO exception text can contain paths or document content.
        send({"error": "engine_error"})
        return 1
    return 0


class Failure(Exception):
    pass


def run(params: dict[str, Any], send: Callable[[dict[str, Any]], None]) -> dict[str, int]:
    import uno
    from com.sun.star.beans import PropertyValue

    def prop(name: str, value: Any) -> Any:
        item = PropertyValue()
        item.Name, item.Value = name, value
        return item

    exporting = "input" in params
    factory, filter_name, service = ("", "", "") if exporting else FILTERS[params["type"]]
    started = time.monotonic()
    process = None
    # With "attach" the parent has already started LibreOffice, restricted, and this only connects to it.
    if not params.get("attach"):
        process = subprocess.Popen(  # noqa: S603 - argument list built by the parent from the detected installation
            [params["soffice"], *engine_arguments(params["profile_url"], params["pipe"])],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    desktop = None
    try:
        send({"progress": 10})
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        while True:
            try:
                context = resolver.resolve("uno:pipe,name=" + params["pipe"] + ";urp;StarOffice.ComponentContext")
                break
            except Exception:
                if process is not None and process.poll() is not None:
                    raise Failure("engine_stopped") from None
                if time.monotonic() - started > CONNECT_SECONDS:
                    raise Failure("engine_not_ready") from None
                time.sleep(0.1)
        connected = time.monotonic()
        send({"progress": 40})
        desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        # MacroExecutionMode 0 = never execute; UpdateDocMode 0 = do not update links.
        safe = (prop("Hidden", True), prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0))
        target = Path(params["output"])
        if exporting:
            options = (*safe, prop("ReadOnly", True), prop("FilterName", params["input_filter"]))
            document = desktop.loadComponentFromURL(Path(params["input"]).as_uri(), "_blank", 0, options)
            if document is None:
                raise Failure("input_did_not_open")
            try:
                chosen = next((name for kind, name in PDF_FILTERS if document.supportsService(kind)), None)
                if chosen is None:
                    raise Failure("output_wrong_type")
                document.storeToURL(target.as_uri(), (prop("FilterName", chosen),))
            finally:
                document.close(True)
            return {
                "engine_start_ms": round((connected - started) * 1000),
                "export_ms": round((time.monotonic() - connected) * 1000),
            }
        document = desktop.loadComponentFromURL(factory, "_blank", 0, safe)
        try:
            if params.get("content"):
                insert_content(document, params["content"])
            document.storeToURL(target.as_uri(), (prop("FilterName", filter_name),))
        finally:
            document.close(True)
        created = time.monotonic()
        send({"progress": 75})
        reopened = desktop.loadComponentFromURL(target.as_uri(), "_blank", 0, safe)
        if reopened is None:
            raise Failure("output_did_not_open")
        try:
            if not reopened.supportsService(service):
                raise Failure("output_wrong_type")
        finally:
            reopened.close(True)
        return {
            "engine_start_ms": round((connected - started) * 1000),
            "create_ms": round((created - connected) * 1000),
            "reopen_ms": round((time.monotonic() - created) * 1000),
        }
    finally:
        if desktop is not None:
            # The bridge may drop while the engine shuts down.
            with contextlib.suppress(Exception):
                desktop.terminate()
        if process is not None:
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()


def engine_arguments(profile_url: str, pipe: str) -> list[str]:
    return [
        "-env:UserInstallation=" + profile_url, "--headless", "--invisible", "--nologo", "--nodefault", "--norestore",
        "--nolockcheck", "--accept=pipe,name=" + pipe + ";urp;",
    ]


def insert_content(document: Any, content: dict[str, Any]) -> None:
    """Writes the title and paragraphs into the new blank text document, as literal text."""
    text = document.Text
    cursor = text.createTextCursor()
    cursor.ParaStyleName = "Title"
    text.insertString(cursor, content["title"], False)
    for index, paragraph in enumerate(content["paragraphs"]):
        text.insertControlCharacter(cursor, 0, False)  # 0 = paragraph break
        if index == 0:
            cursor.ParaStyleName = "Standard"
        text.insertString(cursor, paragraph, False)


if __name__ == "__main__":
    sys.exit(main())
