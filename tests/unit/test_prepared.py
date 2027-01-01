"""The engine's files are checked ahead of the first document: once, quietly, and only where there is an engine."""

import threading
from pathlib import Path
from unittest import mock

from engine import mac_documents
from ioai_launcher import prepared


def test_the_engine_is_checked_once_for_any_number_of_loads() -> None:
    done = threading.Event()
    with (mock.patch.object(prepared, "SECONDS", 0), mock.patch.object(prepared, "_begun", threading.Lock()),
          mock.patch.object(prepared, "check", side_effect=done.set) as check):
        for _ in range(3):
            prepared.later()
        assert done.wait(5)
        assert check.call_count == 1


def test_a_changed_engine_does_not_disturb_the_start() -> None:
    with (mock.patch.object(mac_documents, "available", return_value=True),
          mock.patch.object(mac_documents, "paths", return_value=(Path("helper"), Path("engine"))),
          mock.patch.object(mac_documents, "ensure_engine", side_effect=ValueError) as ensure):
        prepared.check()
    ensure.assert_called_once_with(Path("engine"))
    assert prepared.finished.is_set()


def test_nothing_is_read_without_an_engine() -> None:
    with (mock.patch.object(mac_documents, "available", return_value=False),
          mock.patch.object(mac_documents, "ensure_engine") as ensure):
        prepared.check()
    ensure.assert_not_called()
