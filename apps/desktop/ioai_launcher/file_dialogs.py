"""The system's own open and save dialogs, for the Windows and Linux windows.

A dialog only returns a path the person chose. Whether that file may be read, and by what, is decided by the service.
"""

from collections.abc import Callable
from typing import Any

from core import document_views
from core.document_access import ALLOWED_SUFFIXES, GRANTS
from core.locker import SUFFIX as LOCKED_SUFFIX
from core.locker_views import LOCKABLE
from engine import mac_live, pdf_views
from engine.extract import SUFFIXES as TEXT_SUFFIXES
from engine.pdf import IMAGE_SUFFIXES
from engine.translate import DOCUMENT_SUFFIXES


def patterns(suffixes: tuple[str, ...], *, both_cases: bool) -> str:
    """`*.pdf;*.docx`. GTK compares the case of names, so there the capital form is listed as well."""
    names = [form for suffix in suffixes for form in ((suffix, suffix.upper()) if both_cases else (suffix,))]
    return ";".join(f"*{name}" for name in names)


def connect(window: Any, dialogs: Any, folder: Callable[[], str], *, both_cases: bool = False) -> None:
    """`dialogs` is pywebview's `FileDialog`."""

    def choose(label: str, suffixes: tuple[str, ...], several: bool = False) -> list[str]:
        chosen = window.create_file_dialog(
            dialogs.OPEN, directory=folder(), allow_multiple=several,
            file_types=(f"{label} ({patterns(suffixes, both_cases=both_cases)})",),
        )
        return [str(item) for item in chosen or ()]

    def one(label: str, suffixes: tuple[str, ...]) -> str | None:
        chosen = choose(label, suffixes)
        return chosen[0] if chosen else None

    def destination(suffix: str, name: str = "Untitled") -> str | None:
        chosen = window.create_file_dialog(
            dialogs.SAVE, directory=folder(), save_filename=name + suffix, file_types=(f"Document (*{suffix})",)
        )
        if not chosen:
            return None
        return str(chosen) if isinstance(chosen, str) else str(chosen[0])

    document_views.set_file_picker(lambda: one("Documents", ALLOWED_SUFFIXES))
    document_views.set_save_picker(destination)
    document_views.set_image_picker(lambda: one("Pictures", IMAGE_SUFFIXES))
    document_views.set_media_picker(lambda: one("Sound or video", mac_live.MEDIA_SUFFIXES))
    document_views.set_any_picker(lambda: one("Files", (*LOCKABLE, LOCKED_SUFFIX)))
    document_views.set_many_picker(lambda: choose("Files", LOCKABLE, several=True))
    document_views.set_text_picker(lambda: one("Documents", TEXT_SUFFIXES))
    document_views.set_translation_picker(lambda: one("Documents", DOCUMENT_SUFFIXES))
    document_views.set_signed_picker(lambda suffix: one("Signed file", (suffix,)))


def disconnect() -> None:
    """Nothing can be picked any more, and what was picked is forgotten."""
    for clear in (
        document_views.set_file_picker, document_views.set_save_picker, document_views.set_image_picker,
        document_views.set_any_picker, document_views.set_many_picker, document_views.set_text_picker,
        document_views.set_translation_picker, document_views.set_signed_picker,
    ):
        clear(None)
    document_views.set_media_picker(None)
    mac_live.print_pdf = pdf_views.print_pdf = mac_live.toggle_fullscreen = None
    GRANTS.clear()
