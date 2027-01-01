"""Spelling with the checker that is part of macOS, and on Linux with Enchant and the installed dictionaries, and on
Windows with the checker that is part of it. It works on this computer; nothing is sent anywhere or learned."""

from __future__ import annotations

import ctypes
import re
import sys
import threading
from collections.abc import Callable
from typing import Any

LANGUAGES = ("en", "en_IN", "en_GB", "hi")
LIMIT = 60          # different words shown at once
_MAX_TEXT = 200_000


def check(text: str, language: str) -> list[dict[str, Any]]:
    """Unknown words in the order of the text, each once, with how often it occurs and what may be meant."""
    if language not in LANGUAGES or len(text) > _MAX_TEXT:
        raise ValueError
    if sys.platform == "linux":
        with _ENCHANT:
            return _check_linux(text, language)
    if sys.platform == "win32":
        from engine import windows_shell

        return windows_shell.spelling(_WORD.finditer(text), _WINDOWS[language], LIMIT)
    return _on_main(lambda: _check(text, language))


_ENCHANT = threading.Lock()
# Letters with the vowel signs of Hindi, which Python does not count as letters, and an apostrophe inside a word.
_LETTERS = r"[^\W\d_\u0900-\u097f]|[\u0900-\u0963\u0971-\u097f\u200c\u200d]"
_WORD = re.compile(rf"(?:{_LETTERS})+(?:['\u2019](?:{_LETTERS})+)*")
_DICTIONARIES = {"en": ("en_US", "en_GB"), "en_IN": ("en_IN", "en_GB"), "en_GB": ("en_GB",), "hi": ("hi_IN", "hi")}

_WINDOWS = {"en": ("en-US", "en-GB"), "en_IN": ("en-IN", "en-GB"), "en_GB": ("en-GB",), "hi": ("hi-IN",)}


def _check_linux(text: str, language: str) -> list[dict[str, Any]]:
    try:
        library = ctypes.CDLL("libenchant-2.so.2")
    except OSError as error:
        raise ValueError("no spelling checker on this computer") from error
    address, size = ctypes.c_void_p, ctypes.c_ssize_t
    for name, result, arguments in (
        ("enchant_broker_init", address, []),
        ("enchant_broker_free", None, [address]),
        ("enchant_broker_request_dict", address, [address, ctypes.c_char_p]),
        ("enchant_broker_free_dict", None, [address, address]),
        ("enchant_dict_check", ctypes.c_int, [address, ctypes.c_char_p, size]),
        ("enchant_dict_suggest", ctypes.POINTER(ctypes.c_char_p),
         [address, ctypes.c_char_p, size, ctypes.POINTER(ctypes.c_size_t)]),
        ("enchant_dict_free_string_list", None, [address, ctypes.POINTER(ctypes.c_char_p)]),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    broker = library.enchant_broker_init()
    book = None
    try:
        for tag in _DICTIONARIES[language]:
            book = library.enchant_broker_request_dict(broker, tag.encode())
            if book:
                break
        if not book:
            raise ValueError("language not on this computer")
        found: dict[str, dict[str, Any]] = {}
        for match in _WORD.finditer(text):
            word = match[0]
            if word in found:
                found[word]["count"] += 1
                continue
            data = word.replace("\u2019", "'").encode()
            if len(found) >= LIMIT or len(data) > 100 or library.enchant_dict_check(book, data, len(data)) <= 0:
                continue
            count = ctypes.c_size_t()
            guesses = library.enchant_dict_suggest(book, data, len(data), ctypes.byref(count))
            found[word] = {"word": word, "count": 1, "guesses": [
                guesses[index].decode("utf-8", "replace") for index in range(min(count.value, 6))] if guesses else []}
            if guesses:
                library.enchant_dict_free_string_list(book, guesses)
        return list(found.values())
    finally:
        if book:
            library.enchant_broker_free_dict(broker, book)
        library.enchant_broker_free(broker)


def _check(text: str, language: str) -> list[dict[str, Any]]:
    import AppKit

    checker = AppKit.NSSpellChecker.sharedSpellChecker()
    known = {str(name) for name in checker.availableLanguages()}
    if language not in known:
        language = language[:2]
        if language not in known:
            raise ValueError("language not on this Mac")
    # Positions count UTF-16 units, as the checker does.
    units, start, found = text.encode("utf-16-le"), 0, {}
    length = len(units) // 2
    while start < length:
        place, _ = checker.checkSpellingOfString_startingAt_language_wrap_inSpellDocumentWithTag_wordCount_(
            text, start, language, False, 0, None)
        if not place.length or place.location < start or place.location >= length:
            break
        start = place.location + place.length
        word = units[place.location * 2:start * 2].decode("utf-16-le", "ignore")
        if word in found:
            found[word]["count"] += 1
        elif len(found) < LIMIT and word.strip():
            options = checker.guessesForWordRange_inString_language_inSpellDocumentWithTag_(place, text, language, 0)
            found[word] = {"word": word, "count": 1, "guesses": [str(item) for item in options or ()][:6]}
    return list(found.values())


def _on_main(work: Callable[[], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """AppKit belongs to the main thread; the request came in on another one. Without a running window, here."""
    import AppKit
    from Foundation import NSThread

    if NSThread.isMainThread() or AppKit.NSApp() is None or not AppKit.NSApp().isRunning():
        return work()
    from PyObjCTools import AppHelper

    done, answer = threading.Event(), []

    def run() -> None:
        try:
            answer.append(work())
        except Exception as error:
            answer.append(error)
        finally:
            done.set()

    AppHelper.callAfter(run)
    if not done.wait(15):
        raise OSError("spelling took too long")
    if isinstance(answer[0], Exception):
        raise ValueError("spelling failed") from answer[0]
    return answer[0]
