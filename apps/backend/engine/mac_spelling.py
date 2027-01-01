"""Spelling with the checker that is part of macOS. It works on this Mac; nothing is sent anywhere or learned."""

from __future__ import annotations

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
    return _on_main(lambda: _check(text, language))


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
