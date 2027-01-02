"""Two services of Windows itself, called directly: show a file in its folder, and check spelling.

Both are COM interfaces with fixed layouts (shobjidl_core.h, spellcheck.h). Nothing is opened, sent or learned.
"""

from __future__ import annotations

import ctypes
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

_FACTORY = uuid.UUID("7ab36653-1796-484b-bdfa-e74f1db7c1dc")
_FACTORY_INTERFACE = uuid.UUID("8e018a9d-2415-4677-bf08-794ea61f94bb")
_IN_PROCESS, _MULTITHREADED, _ONE_THREAD, _OTHER_MODE = 1, 0, 2, -2147417850  # the last: already set up another way
_ADDRESS = ctypes.c_void_p
_GUESSES = 6
AGAIN_SECONDS = 2.0


@contextmanager
def _com(mode: int = _MULTITHREADED) -> Iterator[Any]:
    ole = ctypes.WinDLL("ole32")  # type: ignore[attr-defined,unused-ignore]
    ole.CoTaskMemFree.argtypes, ole.CoTaskMemFree.restype = [_ADDRESS], None
    started = ctypes.c_long(ole.CoInitializeEx(None, mode)).value
    if started < 0 and started != _OTHER_MODE:
        raise OSError("Windows services are not available")
    try:
        yield ole
    finally:
        if started >= 0:
            ole.CoUninitialize()


def _call(thing: Any, slot: int, types: tuple[Any, ...] = (), values: tuple[Any, ...] = ()) -> int:
    """The method at `slot` of the object's table. The first three belong to every object; 2 releases it."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(_ADDRESS)))[0]
    function: Callable[..., int] = ctypes.CFUNCTYPE(ctypes.c_long, _ADDRESS, *types)(table[slot] or 0)
    return function(thing, *values)


@contextmanager
def _made(thing: Any, slot: int, types: tuple[Any, ...] = (), values: tuple[Any, ...] = ()) -> Iterator[Any]:
    """An object that the method hands out, released afterwards. None if it gives none."""
    made = _ADDRESS()
    code = _call(thing, slot, (*types, ctypes.POINTER(_ADDRESS)), (*values, ctypes.byref(made)))
    try:
        yield made if code == 0 and made.value else None
    finally:
        if made.value:
            _call(made, 2)


def show_in_folder(path: Path) -> None:
    """File Explorer with the file selected. The name is never part of a command line.

    Seen on Windows: a request that has to open the window shows the folder but may not select the file, and the same
    request selects it once the window is there. So it is repeated once, without keeping the caller waiting.
    """
    answer: Future[None] = Future()
    threading.Thread(target=_show, args=(path, answer), name="ioai-show-in-folder", daemon=True).start()
    answer.result()


def _show(path: Path, answer: Future[None]) -> None:
    try:
        with _com(_ONE_THREAD):
            _select(path)
            answer.set_result(None)
            time.sleep(AGAIN_SECONDS)
            with suppress(OSError):  # the file may be gone by now
                _select(path)
    except Exception as error:
        if not answer.done():
            answer.set_exception(error)


def _select(path: Path) -> None:
    shell = ctypes.WinDLL("shell32")  # type: ignore[attr-defined,unused-ignore]
    shell.ILCreateFromPathW.argtypes, shell.ILCreateFromPathW.restype = [ctypes.c_wchar_p], _ADDRESS
    shell.ILFree.argtypes, shell.ILFree.restype = [_ADDRESS], None
    shell.SHOpenFolderAndSelectItems.argtypes = [_ADDRESS, ctypes.c_uint, _ADDRESS, ctypes.c_uint32]
    item = shell.ILCreateFromPathW(str(path))
    if not item:
        raise OSError("the folder cannot be shown")
    try:
        if shell.SHOpenFolderAndSelectItems(item, 0, None, 0) != 0:
            raise OSError("the folder cannot be shown")
    finally:
        shell.ILFree(item)


def spelling(words: Iterable[Any], languages: tuple[str, ...], limit: int) -> list[dict[str, Any]]:
    """Unknown words among the matches, each once, with how often it occurs and what may be meant."""
    with _com() as ole:
        factory = _ADDRESS()
        if ole.CoCreateInstance(_FACTORY.bytes_le, None, _IN_PROCESS, _FACTORY_INTERFACE.bytes_le,
                                ctypes.byref(factory)) != 0 or not factory.value:
            raise ValueError("no spelling checker on this computer")
        try:
            for language in languages:
                known = ctypes.c_int()
                if (_call(factory, 4, (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)),
                          (language, ctypes.byref(known))) == 0 and known.value):
                    with _made(factory, 5, (ctypes.c_wchar_p,), (language,)) as checker:
                        if checker is not None:
                            return _unknown(ole, checker, words, limit)
            raise ValueError("language not on this computer")
        finally:
            _call(factory, 2)


def _unknown(ole: Any, checker: Any, words: Iterable[Any], limit: int) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    right: set[str] = set()
    for match in words:
        word = match[0]
        if word in found:
            found[word]["count"] += 1
            continue
        plain = word.replace("\u2019", "'")
        if word in right or len(found) >= limit or len(plain) > 100:
            continue
        with _made(checker, 4, (ctypes.c_wchar_p,), (plain,)) as errors:
            wrong = False
            if errors is not None:
                with _made(errors, 3) as first:
                    wrong = first is not None
        if wrong:
            found[word] = {"word": word, "count": 1, "guesses": _guesses(ole, checker, plain)}
        else:
            right.add(word)
    return list(found.values())


def _guesses(ole: Any, checker: Any, word: str) -> list[str]:
    options: list[str] = []
    with _made(checker, 5, (ctypes.c_wchar_p,), (word,)) as strings:
        while strings is not None and len(options) < _GUESSES:
            text, count = _ADDRESS(), ctypes.c_ulong()
            if _call(strings, 3, (ctypes.c_ulong, ctypes.POINTER(_ADDRESS), ctypes.POINTER(ctypes.c_ulong)),
                     (1, ctypes.byref(text), ctypes.byref(count))) != 0 or not text.value:
                break
            options.append(ctypes.wstring_at(text.value))
            ole.CoTaskMemFree(text)
    # Suggest answers with the word itself when it finds nothing wrong.
    return [option for option in options if option != word]
