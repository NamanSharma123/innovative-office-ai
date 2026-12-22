"""Runs inside the restricted soffice.bin of an embedded editor, under LibreOffice's own Python (ADR 0009).

Standard library and UNO only. There is no UNO endpoint to connect to: the application copies this file into the
launch's private profile, LibreOffice loads it as a start-up job, and it talks to the application over two anonymous
pipe handles that the application duplicated into this process before it ran. An anonymous pipe has no name.

It offers a fixed list of commands. There is no general UNO access, no path other than a file name inside the session's
working folder, and every failure is a fixed error code (UNO exception text can contain paths or document content).
Protocol: one JSON request per line `{"id", "cmd", "params"}`; one reply per request `{"id", "ok"}` or
`{"id", "error"}`; `{"event": ...}` lines for everything else.

It also owns the editor's file commands: Save, Save As, PDF export and Close are turned into requests to the
application, and commands that would open another document or window are refused. The application decides where
anything is saved.

The module imports without UNO (the application's tests read its tables); UNO is imported inside functions.
"""

import contextlib
import json
import os
import re
import stat
import threading
from pathlib import Path
from typing import Any

CHANNEL_FILE = "ioai-channel.json"
IMPLEMENTATION = "com.innovativeais.ioai.Agent"
MAX_LINE = 64 * 1024
FACTORIES = {
    "writer": ("private:factory/swriter", "MS Word 2007 XML", ".docx", "writer_pdf_Export"),
    "sheets": ("private:factory/scalc", "Calc MS Excel 2007 XML", ".xlsx", "calc_pdf_Export"),
    "slides": ("private:factory/simpress", "Impress MS PowerPoint 2007 XML", ".pptx", "impress_pdf_Export"),
}
# What may be opened from the private working folder, by extension: the kind and the input filter that is FORCED, so the
# format is never guessed from content (ADR 0003, layer 1 and the 2026-12-02 addendum). Nothing else can be opened.
OPEN_FILTERS = {
    ".docx": ("writer", "MS Word 2007 XML"),
    ".xlsx": ("sheets", "Calc MS Excel 2007 XML"),
    ".pptx": ("slides", "Impress MS PowerPoint 2007 XML"),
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
    "find_replace": (".uno:SearchDialog", {}),
    "page_setup": (".uno:PageFormatDialog", {}),
    "styles": (".uno:DesignerDialog", {}),
    "sort_ascending": (".uno:SortAscending", {}), "sort_descending": (".uno:SortDescending", {}),
    "autofilter": (".uno:DataFilterAutoFilter", {}),
    "insert_chart": (".uno:InsertObjectChart", {}),
    "insert_sheet": (".uno:Insert", {}),
    "merge_cells": (".uno:ToggleMergeCells", {}),
    "currency": (".uno:NumberFormatCurrency", {}), "percent": (".uno:NumberFormatPercent", {}),
    "new_slide": (".uno:InsertPage", {}), "duplicate_slide": (".uno:DuplicatePage", {}),
    "delete_slide": (".uno:DeletePage", {}),
    "slide_up": (".uno:MovePageUp", {}), "slide_down": (".uno:MovePageDown", {}),
    "slide_layout": (".uno:AssignLayout", {"value": ("WhatLayout", "layout")}),
    "start_show": (".uno:Presentation", {}),
    "print": (".uno:Print", {}),
    "zoom_in": (".uno:ZoomPlus", {}), "zoom_out": (".uno:ZoomMinus", {}),
}

# File commands of the editor that become a request to the application.
ROUTED = {
    ".uno:Save": "save",
    ".uno:SaveAs": "save_as", ".uno:SaveAsRemote": "save_as", ".uno:SaveACopy": "save_as", ".uno:SaveAll": "save",
    ".uno:ExportToPDF": "export_pdf", ".uno:ExportDirectToPDF": "export_pdf",
    ".uno:CloseDoc": "close", ".uno:CloseWin": "close", ".uno:CloseFrame": "close", ".uno:Quit": "close",
}
# Commands that would open another document or window, send the document somewhere, or reach macros: refused.
BLOCKED = frozenset({
    ".uno:Open", ".uno:OpenRemote", ".uno:OpenTemplate", ".uno:OpenUrl", ".uno:NewDoc", ".uno:AddDirect",
    ".uno:AutoPilotMenu", ".uno:NewWindow", ".uno:RecentFileList", ".uno:PickList", ".uno:Reload", ".uno:EditDoc",
    ".uno:ExportTo", ".uno:ExportToEPUB", ".uno:ExportDirectToEPUB", ".uno:WebHtml", ".uno:SaveAsTemplate",
    ".uno:SendMail", ".uno:SendMailDocAsPDF", ".uno:SendMailDocAsMS", ".uno:SendMailDocAsOOo", ".uno:SendToMenu",
    ".uno:VersionDialog", ".uno:CheckIn", ".uno:CheckOut", ".uno:Signature",
    ".uno:RunMacro", ".uno:MacroDialog", ".uno:MacroRecorder", ".uno:ScriptOrganizer", ".uno:BasicIDEAppear",
    ".uno:MacroOrganizer", ".uno:MacroSignature",
    ".uno:HyperlinkDialog", ".uno:OpenHyperlinkOnCursor", ".uno:HelpIndex", ".uno:HelpReport",
    ".uno:OptionsTreeDialog", ".uno:AdditionsDialog", ".uno:ShowLicense", ".uno:OnlineUpdate",
    ".uno:InsertAVMedia", ".uno:InsertObjectFloatingFrame", ".uno:InsertObjectPlugin",
    ".uno:InsertObject", ".uno:InsertGraphic", ".uno:InsertDoc", ".uno:InsertFile",
    ".uno:InsertExternalDataSource", ".uno:EditLinks", ".uno:UpdateAllLinks", ".uno:UpdateLinks",
    ".uno:OpenHyperlink", ".uno:HyperlinkOpen", ".uno:EditHyperlink", ".uno:InsertHyperlink",
    ".uno:ExtendedHelp", ".uno:HelpTip", ".uno:SafeMode", ".uno:StartCenter",
})
_BLOCKED_NAMES = frozenset(name.casefold() for name in BLOCKED | ROUTED.keys())
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)


def route(url: str) -> str | None:
    """What to do with a command the editor is asked to run: a request name, "blocked", or None (let it run)."""
    # The frame handles local UNO actions. Never delegate a document-supplied URI, share,
    # alternative protocol or encoded command name to the next dispatch provider.
    command = url.partition("?")[0]
    if not re.fullmatch(r"\.uno:[A-Za-z0-9_.-]+", command):
        return "blocked"
    if command in ROUTED:
        return ROUTED[command]
    if command.casefold() in _BLOCKED_NAMES:
        return "blocked"
    return None


class Failure(Exception):
    pass


def _property(name: str, value: Any) -> Any:
    from com.sun.star.beans import PropertyValue  # type: ignore[import-not-found,unused-ignore]

    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


def _interceptor(say: Any) -> Any:
    import unohelper  # type: ignore[import-not-found,unused-ignore]
    from com.sun.star.frame import (  # type: ignore[import-not-found,unused-ignore]
        FeatureStateEvent,
        XDispatch,
        XDispatchProviderInterceptor,
    )

    class Routed(unohelper.Base, XDispatch):  # type: ignore[misc,unused-ignore]
        def __init__(self, action: str) -> None:
            self.action = action

        def dispatch(self, url: Any, arguments: Any) -> None:
            if self.action != "blocked":
                say({"event": "request", "name": self.action})

        def addStatusListener(self, listener: Any, url: Any) -> None:  # noqa: N802 - UNO interface
            event = FeatureStateEvent()
            event.FeatureURL, event.IsEnabled, event.Requery = url, self.action != "blocked", False
            listener.statusChanged(event)

        def removeStatusListener(self, listener: Any, url: Any) -> None:  # noqa: N802 - UNO interface
            pass

    class Interceptor(unohelper.Base, XDispatchProviderInterceptor):  # type: ignore[misc,unused-ignore]
        def __init__(self) -> None:
            self.slave: Any = None
            self.master: Any = None

        def queryDispatch(self, url: Any, target: str, flags: int) -> Any:  # noqa: N802 - UNO interface
            action = route(url.Complete)
            if action is not None:
                return Routed(action)
            return self.slave.queryDispatch(url, target, flags) if self.slave is not None else None

        def queryDispatches(self, requests: Any) -> Any:  # noqa: N802 - UNO interface
            return tuple(self.queryDispatch(r.FeatureURL, r.FrameName, r.SearchFlags) for r in requests)

        def getSlaveDispatchProvider(self) -> Any:  # noqa: N802 - UNO interface
            return self.slave

        def setSlaveDispatchProvider(self, provider: Any) -> None:  # noqa: N802 - UNO interface
            self.slave = provider

        def getMasterDispatchProvider(self) -> Any:  # noqa: N802 - UNO interface
            return self.master

        def setMasterDispatchProvider(self, provider: Any) -> None:  # noqa: N802 - UNO interface
            self.master = provider

    return Interceptor()


class Commands:
    """The fixed commands. Always called on LibreOffice's main thread."""

    def __init__(self, context: Any, working: Path, say: Any) -> None:
        self.context, self.working, self.say = context, working, say
        self.desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        self.document: Any = None
        self.interceptor: Any = None
        self.key_handler: Any = None
        self.kind = ""

    def target(self, name: Any, suffix: str) -> Path:
        """A file inside the working folder, by a plain name. Never a path."""
        if not isinstance(name, str) or not _FILE_NAME.fullmatch(name) or name.endswith((" ", ".")):
            raise Failure("bad_name")
        if _DEVICE.fullmatch(name.partition(".")[0].rstrip()):
            raise Failure("bad_name")
        path = self.working / (name if name.lower().endswith(suffix) else name + suffix)
        try:
            info = path.lstat()
        except FileNotFoundError:
            return path
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise Failure("bad_name")
        return path

    def require_document(self) -> Any:
        if self.document is None:
            raise Failure("no_document")
        return self.document

    def handle(self, command: str, params: dict[str, Any]) -> Any:
        if command == "ping":
            return True
        if command == "new":
            return self.new(params.get("kind"))
        if command == "open":
            return self.open(params.get("name"))
        if command == "show":
            controller = self.require_document().getCurrentController()
            controller.getFrame().getContainerWindow().setVisible(True)
            self.tidy(self.document)  # after showing: LibreOffice builds its toolbars with the visible window
            return True
        if command == "reshow":
            # The frame is shown but nothing is drawn in it: hide and show the editor's own window once more so that
            # LibreOffice lays out and paints its child windows. Nothing is saved, loaded or changed in the document.
            window = self.require_document().getCurrentController().getFrame().getContainerWindow()
            window.setVisible(False)
            window.setVisible(True)
            self.tidy(self.document)
            return True
        if command == "window":
            window = self.require_document().getCurrentController().getFrame().getContainerWindow()
            return int(window.getWindowHandle((), 1))  # com.sun.star.lang.SystemDependent.SYSTEM_WIN32
        if command == "state":
            return {"kind": self.kind, "modified": bool(self.require_document().isModified())}
        if command == "store_copy":
            return self.store_copy(params.get("name"))
        if command == "mark_saved":
            self.require_document().setModified(False)
            return True
        if command == "export_pdf":
            return self.export_pdf(params.get("name"))
        if command == "dispatch":
            return self.dispatch(params)
        raise Failure("unknown_command")

    def new(self, kind: Any) -> bool:
        if self.document is not None:
            raise Failure("document_exists")
        if kind not in FACTORIES:
            raise Failure("bad_kind")
        # Hidden: the window exists but is not shown, so the application can place it before it appears.
        # MacroExecutionMode 0 = never execute; UpdateDocMode 0 = do not update links.
        options = (_property("Hidden", True), _property("MacroExecutionMode", 0), _property("UpdateDocMode", 0))
        document = self.desktop.loadComponentFromURL(FACTORIES[kind][0], "_blank", 0, options)
        if document is None:
            raise Failure("input_did_not_open")
        self.interceptor = _interceptor(self.say)
        document.getCurrentController().getFrame().registerDispatchProviderInterceptor(self.interceptor)
        self.document, self.kind = document, str(kind)
        self.refuse_shortcuts(document)
        return True

    def open(self, name: Any) -> str:
        """Opens a file that the application placed in the working folder, by plain name. The filter comes from the
        extension and is forced; macros never run and links are not updated. Returns the kind."""
        if self.document is not None:
            raise Failure("document_exists")
        if not isinstance(name, str) or not _FILE_NAME.fullmatch(name):
            raise Failure("bad_name")
        suffix = Path(name).suffix.lower()
        if suffix not in OPEN_FILTERS:
            raise Failure("bad_name")
        kind, filter_name = OPEN_FILTERS[suffix]
        path = self.target(name, suffix)
        if not path.is_file():
            raise Failure("input_did_not_open")
        options = (
            _property("Hidden", True), _property("MacroExecutionMode", 0), _property("UpdateDocMode", 0),
            _property("FilterName", filter_name), _property("ReadOnly", False),
        )
        document = self.desktop.loadComponentFromURL(path.as_uri(), "_blank", 0, options)
        if document is None:
            raise Failure("input_did_not_open")
        self.interceptor = _interceptor(self.say)
        document.getCurrentController().getFrame().registerDispatchProviderInterceptor(self.interceptor)
        self.document, self.kind = document, kind
        self.refuse_shortcuts(document)
        return kind

    @staticmethod
    def tidy(document: Any) -> None:
        """The application has its own Save, export and print controls, so LibreOffice's standard toolbar is not shown
        a second time, and the sidebar starts closed (View > Sidebar brings it back). Appearance only: a failure here
        never stops a document from opening."""
        controller = document.getCurrentController()
        with contextlib.suppress(Exception):
            controller.getFrame().LayoutManager.hideElement("private:resource/toolbar/standardbar")
        with contextlib.suppress(Exception):
            controller.getSidebar().setVisible(False)

    def refuse_shortcuts(self, document: Any) -> None:
        """Ctrl+O and Ctrl+N are dispatched past the frame's interceptor (measured, also with the commands disabled in
        the configuration and the keys unbound). They are consumed before LibreOffice's accelerators see them."""
        import unohelper  # type: ignore[import-not-found,unused-ignore]
        from com.sun.star.awt import XKeyHandler  # type: ignore[import-not-found,unused-ignore]

        control, key_n, key_o = 2, 525, 526  # com.sun.star.awt.KeyModifier.MOD1, Key.N, Key.O

        class Refuse(unohelper.Base, XKeyHandler):  # type: ignore[misc,unused-ignore]
            def keyPressed(self, event: Any) -> bool:  # noqa: N802 - UNO interface
                return bool(event.Modifiers & control) and event.KeyCode in (key_n, key_o)

            def keyReleased(self, event: Any) -> bool:  # noqa: N802 - UNO interface
                return False

            def disposing(self, source: Any) -> None:
                pass

        self.key_handler = Refuse()
        document.getCurrentController().addKeyHandler(self.key_handler)

    def store_copy(self, name: Any) -> int:
        """Writes the document to the working folder. It does not change the document's location or modified state:
        it counts as saved only when the application has put the file where the person asked and says so."""
        document = self.require_document()
        _, filter_name, suffix, _ = FACTORIES[self.kind]
        path = self.target(name, suffix)
        document.storeToURL(path.as_uri(), (_property("FilterName", filter_name),))
        return path.stat().st_size

    def export_pdf(self, name: Any) -> int:
        document = self.require_document()
        path = self.target(name, ".pdf")
        document.storeToURL(path.as_uri(), (_property("FilterName", FACTORIES[self.kind][3]),))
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
            integer = isinstance(value, int) and not isinstance(value, bool)
            if kind == "name" and isinstance(value, str) and 1 <= len(value) <= 100 and value.isprintable():
                arguments.append(_property(property_name, value))
            elif kind == "size" and (integer or isinstance(value, float)) and 1 <= value < 401:
                arguments.append(_property(property_name, float(value)))
            elif integer and ((kind == "count" and 1 <= value <= 200) or (kind == "layout" and 0 <= value <= 40)):
                arguments.append(_property(property_name, int(value)))
            else:
                raise Failure("bad_arguments")
        frame = self.require_document().getCurrentController().getFrame()
        manager = self.context.ServiceManager
        helper = manager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", self.context)
        helper.executeDispatch(frame, url, "", 0, tuple(arguments))
        return True


def _serve(context: Any, read_handle: int, write_handle: int, working: Path) -> None:
    import msvcrt

    import unohelper  # type: ignore[import-not-found,unused-ignore]
    from com.sun.star.awt import XCallback  # type: ignore[import-not-found,unused-ignore]

    out = os.fdopen(msvcrt.open_osfhandle(write_handle, 0), "w", encoding="utf-8")  # type: ignore[attr-defined,unused-ignore]
    source = os.fdopen(msvcrt.open_osfhandle(read_handle, os.O_RDONLY), encoding="utf-8")  # type: ignore[attr-defined,unused-ignore]
    writing = threading.Lock()

    def say(message: dict[str, Any]) -> None:
        with writing, contextlib.suppress(OSError, ValueError):
            out.write(json.dumps(message) + "\n")
            out.flush()

    state: dict[str, Any] = {}

    def answer(identifier: int, command: str, params: dict[str, Any]) -> None:
        try:
            if "commands" not in state:
                state["commands"] = Commands(context, working, say)
            say({"id": identifier, "ok": state["commands"].handle(command, params)})
        except Failure as failure:
            say({"id": identifier, "error": str(failure)})
        except Exception:
            say({"id": identifier, "error": "engine_error"})

    class Work(unohelper.Base, XCallback):  # type: ignore[misc,unused-ignore]
        def __init__(self, function: Any) -> None:
            self.function = function

        def notify(self, data: Any) -> None:
            self.function()

    def on_main_thread(function: Any) -> None:
        service = context.ServiceManager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", context)
        service.addCallback(Work(function), None)

    def abandoned() -> None:
        # The application is gone. Unsaved work is written to the private folder for recovery, then this process ends.
        with contextlib.suppress(Exception):
            commands = state.get("commands")
            if commands is not None and commands.document is not None and commands.document.isModified():
                commands.store_copy("recovery")
        os._exit(0)

    say({"event": "connected"})
    while True:
        line = source.readline(MAX_LINE)
        if not line:
            break
        try:
            request = json.loads(line)
            identifier, command, params = request["id"], str(request["cmd"]), request.get("params") or {}
            if not isinstance(identifier, int) or not isinstance(params, dict):
                raise Failure("bad_request")
        except Exception:
            say({"error": "bad_request"})
            continue
        if command == "shutdown":
            say({"id": identifier, "ok": True})
            os._exit(0)  # one disposable process per document; its profile and folder are removed by the application
        on_main_thread(lambda i=identifier, c=command, p=params: answer(i, c, p))
    watchdog = threading.Timer(15.0, os._exit, args=(1,))
    watchdog.daemon = True
    watchdog.start()
    on_main_thread(abandoned)


def _start(context: Any) -> None:
    # Not `resolve()`: inside the restricted token the parents of the profile folder cannot be examined.
    path = Path(os.path.abspath(__file__)).with_name(CHANNEL_FILE)  # noqa: PTH100
    try:
        setup = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
        read_handle, write_handle, working = int(setup["read"]), int(setup["write"]), Path(str(setup["working"]))
    except (OSError, ValueError, KeyError):
        return
    threading.Thread(target=_serve, args=(context, read_handle, write_handle, working), daemon=True).start()


with contextlib.suppress(ImportError):  # outside LibreOffice there is nothing to register
    import unohelper  # type: ignore[import-not-found,unused-ignore]
    from com.sun.star.task import XJob  # type: ignore[import-not-found,unused-ignore]

    class Agent(unohelper.Base, XJob):  # type: ignore[misc,unused-ignore]
        def __init__(self, context: Any) -> None:
            self.context = context

        def execute(self, arguments: Any) -> Any:
            _start(self.context)
            return ()

    g_ImplementationHelper = unohelper.ImplementationHelper()
    g_ImplementationHelper.addImplementation(Agent, IMPLEMENTATION, (IMPLEMENTATION,))
