"""The dialogs of the Windows and Linux windows reach the services, and are gone when the window closes."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from core import document_views
from ioai_launcher import file_dialogs

DIALOGS = SimpleNamespace(OPEN="open", SAVE="save")


class Window:
    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.answer: Any = None

    def create_file_dialog(self, kind: str, **options: Any) -> Any:
        self.asked.append((kind, options))
        return self.answer


def test_every_service_gets_its_dialog_and_loses_it_again(tmp_path: Path) -> None:
    window = Window()
    file_dialogs.connect(window, DIALOGS, lambda: str(tmp_path), both_cases=True)
    try:
        pickers = (document_views._picker, document_views.image_picker(), document_views.any_picker(),
                   document_views.translation_picker())
        for picker in pickers:
            assert picker is not None
            window.answer = None
            assert picker() is None
            window.answer = ("/a/chosen.file",)
            assert picker() == "/a/chosen.file"
        many, save = document_views.many_picker(), document_views._save_picker
        assert many is not None and save is not None
        window.answer = ("/a", "/b")
        assert many() == ["/a", "/b"] and window.asked[-1][1]["allow_multiple"] is True
        for answer, expected in ((None, None), ("/a/x.pdf", "/a/x.pdf"), (("/a/x.pdf",), "/a/x.pdf")):
            window.answer = answer
            assert save(".pdf") == expected
        assert window.asked[-1][0] == "save" and window.asked[-1][1]["save_filename"] == "Untitled.pdf"
        assert all(options["directory"] == str(tmp_path) for _, options in window.asked)
        assert "*.pdf;*.PDF" in window.asked[0][1]["file_types"][0]
    finally:
        file_dialogs.disconnect()
    assert document_views._picker is None and document_views._save_picker is None
    assert document_views.many_picker() is None and document_views.translation_picker() is None
