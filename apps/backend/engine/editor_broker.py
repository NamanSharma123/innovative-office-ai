"""Runs under LibreOffice's own Python. Standard library and `uno` only. The trusted broker of an embedded editor
(ADR 0009).

It holds the one UNO connection to the restricted editor of an embedded document and offers the application a fixed
list of commands over its own standard input and output (a private pipe of the parent, which no other process can
open). Nothing else can ask it to do anything: there is no general UNO access, no path other than a file name inside
the session's working folder, and every failure is a fixed error code (UNO exception text can contain paths or
document content). Protocol: first line `{"pipe", "root"}`, then one JSON request per line `{"id", "cmd", "params"}`;
one JSON reply per request `{"id", "ok"}` or `{"id", "error"}`. Lines that are not requests are `{"event": ...}`.
"""

import contextlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

CONNECT_SECONDS = 90
MAX_LINE = 64 * 1024
FACTORIES = {
    "writer": ("private:factory/swriter", "MS Word 2007 XML", ".docx", "writer_pdf_Export"),
    "sheets": ("private:factory/scalc", "Calc MS Excel 2007 XML", ".xlsx", "calc_pdf_Export"),
    "slides": ("private:factory/simpress", "Impress MS PowerPoint 2007 XML", ".pptx", "impress_pdf_Export"),
}
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,99}")
# command -> (UNO command, {argument name: (UNO property name, kind)}). Nothing outside this table can be dispatched.
DISPATCH: dict[str, tuple[str, dict[str, tuple[str, str]]]] = {
    "undo": (".uno:Undo", {}), "redo": (".uno:Redo", {}),
    "cut": (".uno:Cut", {}), "copy": (".uno:Copy", {}), "paste": (".uno:Paste", {}),
    "select_all": (".uno:SelectAll", {}),
    "bold": (".uno:Bold", {}), "italic": (".uno:Italic", {}), "underline": (".uno:Underline", {}),
    "align_left": (".uno:LeftPara", {}), "align_center": (".uno:CenterPara", {}),
    "align_right": (".uno:RightPara", {}), "justify": (".uno:JustifyPara", {}),
    "bullets": (".uno:DefaultBullet", {}), "numbering": (".uno:DefaultNumbering", {}),
    "font_name": (".uno:CharFontName", {"value": ("CharFontName.FamilyName", "name")}),
    "font_size": (".uno:FontHeight", {"value": ("FontHeight.Height", "size")}),
    "insert_table": (".uno:InsertTable", {"columns": ("Columns", "count"), "rows": ("Rows", "count")}),
}


class Failure(Exception):
    pass


def main() -> int:
    channel = sys.stdout
    first = sys.stdin.readline(MAX_LINE)

    def send(message: dict[str, Any]) -> None:
        channel.write(json.dumps(message) + "\n")
        channel.flush()

    try:
        setup = json.loads(first)
        broker = Broker(str(setup["pipe"]), Path(str(setup["root"])), send)
        broker.connect()
    except Failure as failure:
        send({"event": "failed", "error": str(failure)})
        return 1
    except Exception:
        send({"event": "failed", "error": "engine_error"})
        return 1
    send({"event": "connected"})
    while True:
        line = sys.stdin.readline(MAX_LINE)
        if not line:  # the application closed the pipe: it is gone
            break
        try:
            request = json.loads(line)
            identifier, command, params = request["id"], str(request["cmd"]), request.get("params") or {}
            if not isinstance(identifier, int) or not isinstance(params, dict):
                raise Failure("bad_request")
        except Exception:
            send({"error": "bad_request"})
            continue
        try:
            send({"id": identifier, "ok": broker.handle(command, params)})
        except Failure as failure:
            send({"id": identifier, "error": str(failure)})
        except Exception:
            send({"id": identifier, "error": "engine_error"})
        if command == "shutdown":
            break
    return 0


class Broker:
    def __init__(self, pipe: str, root: Path, send: Any) -> None:
        self.pipe, self.root, self.send = pipe, root, send
        self.working = root / "working"
        self.desktop: Any = None
        self.context: Any = None
        self.document: Any = None
        self.kind = ""
        if not self.working.is_dir():
            raise Failure("bad_request")

    def prop(self, name: str, value: Any) -> Any:
        from com.sun.star.beans import PropertyValue

        item = PropertyValue()
        item.Name, item.Value = name, value
        return item

    def connect(self) -> None:
        import uno

        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
        started = time.monotonic()
        while True:
            try:
                self.context = resolver.resolve("uno:pipe,name=" + self.pipe + ";urp;StarOffice.ComponentContext")
                break
            except Exception:
                if time.monotonic() - started > CONNECT_SECONDS:
                    raise Failure("engine_not_ready") from None
                time.sleep(0.05)
        self.desktop = self.context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", self.context)

    def target(self, name: Any, suffix: str) -> Path:
        """A file inside the working folder, by a plain name. Never a path."""
        if not isinstance(name, str) or not _FILE_NAME.fullmatch(name) or name.endswith((" ", ".")):
            raise Failure("bad_name")
        return self.working / (name if name.lower().endswith(suffix) else name + suffix)

    def require_document(self) -> Any:
        if self.document is None:
            raise Failure("no_document")
        return self.document

    def handle(self, command: str, params: dict[str, Any]) -> Any:
        if command == "new":
            return self.new(params.get("kind"))
        if command == "show":
            self.window().setVisible(True)
            return True
        if command == "state":
            document = self.require_document()
            return {
                "kind": self.kind, "modified": bool(document.isModified()), "saved_once": bool(document.hasLocation()),
            }
        if command == "store_as":
            return self.store_as(params.get("name"))
        if command == "store":
            document = self.require_document()
            if not document.hasLocation():
                raise Failure("no_location")
            document.store()
            return True
        if command == "export_pdf":
            return self.export_pdf(params.get("name"))
        if command == "dispatch":
            return self.dispatch(params)
        if command == "close":
            if self.document is not None:
                self.document.close(True)
                self.document = None
            return True
        if command == "shutdown":
            with contextlib.suppress(Exception):  # the bridge drops while the editor ends
                if self.document is not None:
                    self.document.close(True)
                    self.document = None
                self.desktop.terminate()
            return True
        raise Failure("unknown_command")

    def new(self, kind: Any) -> bool:
        if self.document is not None:
            raise Failure("document_exists")
        if kind not in FACTORIES:
            raise Failure("bad_kind")
        # Hidden: the window exists but is not shown, so the application can place it before it appears.
        # MacroExecutionMode 0 = never execute; UpdateDocMode 0 = do not update links.
        options = (self.prop("Hidden", True), self.prop("MacroExecutionMode", 0), self.prop("UpdateDocMode", 0))
        self.document = self.desktop.loadComponentFromURL(FACTORIES[kind][0], "_blank", 0, options)
        if self.document is None:
            raise Failure("input_did_not_open")
        self.kind = str(kind)
        return True

    def window(self) -> Any:
        return self.require_document().getCurrentController().getFrame().getContainerWindow()

    def store_as(self, name: Any) -> int:
        document = self.require_document()
        _, filter_name, suffix, _ = FACTORIES[self.kind]
        path = self.target(name, suffix)
        document.storeAsURL(path.as_uri(), (self.prop("FilterName", filter_name),))
        return path.stat().st_size

    def export_pdf(self, name: Any) -> int:
        document = self.require_document()
        path = self.target(name, ".pdf")
        document.storeToURL(path.as_uri(), (self.prop("FilterName", FACTORIES[self.kind][3]),))
        return path.stat().st_size

    def dispatch(self, params: dict[str, Any]) -> bool:
        entry = DISPATCH.get(str(params.get("name")))
        if entry is None:
            raise Failure("unknown_command")
        url, specification = entry
        values = params.get("arguments") or {}
        if not isinstance(values, dict) or set(values) != set(specification):
            raise Failure("bad_arguments")
        arguments = []
        for key, (property_name, kind) in specification.items():
            value = values[key]
            if kind == "name" and isinstance(value, str) and 1 <= len(value) <= 100 and value.isprintable():
                arguments.append(self.prop(property_name, value))
            elif kind == "size" and isinstance(value, int | float) and not isinstance(value, bool) and 1 <= value < 401:
                arguments.append(self.prop(property_name, float(value)))
            elif kind == "count" and isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 200:
                arguments.append(self.prop(property_name, int(value)))
            else:
                raise Failure("bad_arguments")
        frame = self.require_document().getCurrentController().getFrame()
        manager = self.context.ServiceManager
        helper = manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", self.context)
        helper.executeDispatch(frame, url, "", 0, tuple(arguments))
        return True


if __name__ == "__main__":
    sys.exit(main())
