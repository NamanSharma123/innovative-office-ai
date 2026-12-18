"""TEST-SEC-08 (B22, owner-approved refinement): the embedded editor's one audited, fixed-allowlist dispatcher.

The broader prohibition stays: no document-script API anywhere in `engine/`, and `executeDispatch` only at the single
call site in `Commands.dispatch`, whose command URL can only come from the fixed `DISPATCH` table. These tests need no
LibreOffice: a fake UNO context records what would have been dispatched.
"""

import ast
import re
from pathlib import Path
from typing import Any

import pytest

from engine import editor_agent

ENGINE = Path(__file__).resolve().parents[2] / "apps/backend/engine"
ALWAYS_BANNED = ("getScriptProvider", "getScript(", "XScript", "dispatchURL")


class FakeHelper:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def executeDispatch(self, frame: Any, url: str, target: str, flags: int, arguments: tuple[Any, ...]) -> None:  # noqa: N802
        self.calls.append((url, arguments))


class FakeManager:
    def __init__(self, helper: FakeHelper) -> None:
        self.helper = helper

    def createInstanceWithContext(self, name: str, context: Any) -> Any:  # noqa: N802
        if name == "com.sun.star.frame.DispatchHelper":
            return self.helper
        return object()


class FakeContext:
    def __init__(self, helper: FakeHelper) -> None:
        self.ServiceManager = FakeManager(helper)  # noqa: N815


class FakeFrame:
    pass


class FakeController:
    def getFrame(self) -> FakeFrame:  # noqa: N802
        return FakeFrame()


class FakeDocument:
    def getCurrentController(self) -> FakeController:  # noqa: N802
        return FakeController()


@pytest.fixture()
def commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Any, FakeHelper]:
    monkeypatch.setattr(editor_agent, "_property", lambda name, value: (name, value))
    helper = FakeHelper()
    instance = editor_agent.Commands.__new__(editor_agent.Commands)
    instance.context, instance.working, instance.say = FakeContext(helper), tmp_path, lambda message: None
    instance.document = FakeDocument()
    instance.kind = "writer"
    return instance, helper


def test_the_scripting_api_is_banned_everywhere_in_the_engine_code() -> None:
    for source in ENGINE.glob("*.py"):
        text = source.read_text(encoding="utf-8")
        for name in ALWAYS_BANNED:
            assert name not in text, (source.name, name)


def test_execute_dispatch_has_exactly_one_call_site_in_the_audited_dispatcher() -> None:
    sites = []
    for source in ENGINE.glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "executeDispatch":
                sites.append(source.name)
            if isinstance(node, ast.Name) and node.id == "executeDispatch":
                sites.append(source.name)
    assert sites == ["editor_agent.py"]
    tree = ast.parse((ENGINE / "editor_agent.py").read_text(encoding="utf-8"))
    owners = []
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for function in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
            if any(isinstance(n, ast.Attribute) and n.attr == "executeDispatch" for n in ast.walk(function)):
                owners.append(f"{cls.name}.{function.name}")
    assert owners == ["Commands.dispatch"]


def test_the_command_url_comes_only_from_the_fixed_table() -> None:
    tree = ast.parse((ENGINE / "editor_agent.py").read_text(encoding="utf-8"))
    function = next(
        f for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Commands"
        for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "dispatch"
    )
    source = ast.unparse(function)
    assert "DISPATCH.get(" in source
    assert "url, specification = entry" in source
    calls = [
        n for n in ast.walk(function) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "executeDispatch"
    ]
    call = calls[0]
    assert isinstance(call.args[1], ast.Name) and call.args[1].id == "url"
    assert not any(isinstance(n, ast.Name) and n.id == "params" for n in ast.walk(call.args[1]))


def test_every_allowlisted_command_is_a_plain_uno_command_that_is_not_blocked_or_routed() -> None:
    for name, (url, specification) in editor_agent.DISPATCH.items():
        assert re.fullmatch(r"\.uno:[A-Za-z]+", url), (name, url)
        assert url not in editor_agent.BLOCKED and url not in editor_agent.ROUTED, (name, url)
        assert editor_agent.route(url) is None, (name, url)
        forbidden = ("macro", "script", "basic", "open", "mail", "hyperlink", "save")
        assert not any(word in url.lower() for word in forbidden), url
        for argument, (property_name, kind) in specification.items():
            assert kind in {"name", "size", "count", "layout"}, (name, argument)
            assert re.fullmatch(r"[A-Za-z.]+", property_name)


@pytest.mark.parametrize("name", sorted(editor_agent.DISPATCH))
def test_each_allowlisted_command_dispatches_only_its_own_url(commands: Any, name: str) -> None:
    instance, helper = commands
    url, specification = editor_agent.DISPATCH[name]
    samples = {"name": "Noto Sans", "size": 12, "count": 3, "layout": 2}
    arguments = {key: samples[kind] for key, (_, kind) in specification.items()}
    assert instance.handle("dispatch", {"name": name, "arguments": arguments}) is True
    assert [call[0] for call in helper.calls] == [url]
    assert len(helper.calls[0][1]) == len(specification)


@pytest.mark.parametrize(
    "name",
    [
        ".uno:RunMacro", "macro:///Standard.Module1.Main", "vnd.sun.star.script:Standard.Module1.Main?language=Basic",
        ".uno:Open", ".uno:Save", ".uno:SaveAs", ".uno:HyperlinkDialog", "file:///C:/Windows/notepad.exe",
        "https://example.invalid/", "private:factory/swriter", "UNDO", "Undo", "bold ", "", None, 5,
        ["bold"], "__class__",
    ],
)
def test_unknown_or_dynamically_constructed_commands_are_refused(commands: Any, name: Any) -> None:
    instance, helper = commands
    with pytest.raises(editor_agent.Failure, match="unknown_command"):
        instance.handle("dispatch", {"name": name, "arguments": {}})
    assert helper.calls == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("bold", {"value": 1}),                                   # no argument expected
        ("font_name", {}),                                        # missing argument
        ("font_name", {"value": "A", "extra": "B"}),              # extra argument
        ("font_name", {"value": ""}),                             # empty
        ("font_name", {"value": "A" * 101}),                      # too long
        ("font_name", {"value": "Arial\nmacro:///x"}),            # not printable
        ("font_name", {"value": 5}),                              # wrong type
        ("font_size", {"value": 0}),
        ("font_size", {"value": 401}),
        ("font_size", {"value": True}),                           # bool is not a number here
        ("font_size", {"value": "12"}),
        ("insert_table", {"columns": 0, "rows": 2}),
        ("insert_table", {"columns": 201, "rows": 2}),
        ("insert_table", {"columns": 2.5, "rows": 2}),
        ("slide_layout", {"value": -1}),
        ("slide_layout", {"value": 41}),
        ("bold", None),
        ("bold", "x"),
    ],
)
def test_arguments_are_validated_per_command(commands: Any, name: str, arguments: Any) -> None:
    instance, helper = commands
    params = {"name": name, "arguments": arguments}
    if arguments is None:
        params = {"name": name}
    if name == "bold" and arguments is None:
        # no arguments at all is the valid call for a command without arguments
        assert instance.handle("dispatch", params) is True
        return
    with pytest.raises(editor_agent.Failure, match="bad_arguments"):
        instance.handle("dispatch", params)
    assert helper.calls == []


def test_a_dispatch_without_a_document_does_nothing(commands: Any) -> None:
    instance, helper = commands
    instance.document = None
    with pytest.raises(editor_agent.Failure, match="no_document"):
        instance.handle("dispatch", {"name": "bold", "arguments": {}})
    assert helper.calls == []


def test_the_agent_offers_no_command_that_takes_a_url_a_path_or_a_script() -> None:
    allowed = {
        "ping", "new", "show", "window", "state", "store_copy", "mark_saved", "export_pdf", "dispatch", "shutdown",
    }
    source = (ENGINE / "editor_agent.py").read_text(encoding="utf-8")
    handled = set(re.findall(r'command == "([a-z_]+)"', source))
    assert handled == allowed
    for specification in (spec for _, spec in editor_agent.DISPATCH.values()):
        assert all(kind != "path" for _, kind in specification.values())


@pytest.mark.parametrize("url", [
    "smb://canary.lab.test/share", r"\\canary.lab.test\share", "//canary.lab.test/share",
    "vnd.sun.star.webdav://canary.lab.test", "javascript:alert", " https://canary.lab.test",
    ".uno:OPEN", ".uno:openurl?URL=example", ".uno:SaveAs#fragment", "slot:5500", ".uno:%4fpen",
    ".uno:InsertAVMedia", ".uno:UpdateAllLinks", ".uno:InsertExternalDataSource", ".uno:InsertObject",
])
def test_remote_and_alternate_dispatch_forms_never_reach_the_slave(url: str) -> None:
    assert editor_agent.route(url) == "blocked"


@pytest.mark.parametrize("name", ["NUL", "COM1.pdf", "con .docx", "LPT3", "AUX"])
def test_device_names_are_never_output_files(commands: Any, name: str) -> None:
    instance, _ = commands
    with pytest.raises(editor_agent.Failure, match="bad_name"):
        instance.target(name, ".docx")
