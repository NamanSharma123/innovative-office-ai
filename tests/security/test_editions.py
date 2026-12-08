"""Editions and licence enforcement at the API (TEST-LIC). Keys are made for the test and discarded."""

import datetime
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from rest_framework.test import APIRequestFactory
from test_offline_import import PUBLIC, sealed

from core import editions, offline, signed
from core.locker_views import LockerRunView
from engine.pdf_views import PdfRunView
from engine.translate_views import TranslateRunView


@pytest.fixture(autouse=True)
def data(tmp_path: Path, settings: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    settings.IOAI_DATA_DIR = str(tmp_path / "data")
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {"test": PUBLIC})
    yield tmp_path / "data"


def licence(
    data: Path, edition: str, features: tuple[str, ...], expires: str = "2999-01-01", on: datetime.date | None = None
) -> None:
    path = sealed(data.parent / "l.ioailicense", "license", {
        "product": "innovative-office-ai", "license_id": "T", "customer": "Test", "edition": edition,
        "features": list(features), "issued": "2020-01-01", "expires": expires, "installation_id": None,
    })
    offline.import_license(data, path, today=on)


def call(view: Any, body: dict[str, Any]) -> tuple[int, str | None]:
    request = APIRequestFactory().post("/", body, format="json")
    response = view.as_view(authentication_classes=[], permission_classes=[])(request)
    reason = None
    if response.status_code == 403:
        import json

        reason = json.loads(response.content).get("reason")
    return response.status_code, reason


def refused(view: Any, body: dict[str, Any]) -> bool:
    return call(view, body) == (403, "not_licensed")


PDF_MERGE = {"operation": "merge", "documents": ["x"]}
PDF_COMPRESS = {"operation": "compress", "documents": ["x"]}
TRANSLATE = {"direction": "en-hi", "text": "x"}
LOCK = {"operation": "lock", "document": "x", "password": "a long test password"}
UNLOCK = {**LOCK, "operation": "unlock"}


def test_the_editions_build_on_each_other(data: Path) -> None:
    """TEST-LIC-01"""
    standard, professional, enterprise = (set(editions.EDITIONS[n]) for n in ("standard", "professional", "enterprise"))
    assert standard < professional < enterprise == set(editions.EDITIONS["evaluation"])
    assert {"office", "templates", "pdf_basic", "ocr_basic"} == standard
    assert {"ai", "translation", "locker", "macros", "pdf_advanced", "ocr_advanced"} == professional - standard


def test_a_build_without_a_key_limits_nothing(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-LIC-02: the internal evaluation build."""
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {})
    assert all(editions.allowed(data, feature) for feature in editions.FEATURES)
    assert not refused(PdfRunView, PDF_COMPRESS)


def test_what_is_signed_is_what_is_allowed(data: Path) -> None:
    """TEST-LIC-03: refused without a licence; then exactly what the licence lists, whatever it calls itself."""
    assert refused(PdfRunView, PDF_MERGE) and refused(TranslateRunView, TRANSLATE) and refused(LockerRunView, LOCK)
    licence(data, "standard", editions.EDITIONS["standard"])
    assert not refused(PdfRunView, PDF_MERGE)
    assert refused(PdfRunView, PDF_COMPRESS) and refused(TranslateRunView, TRANSLATE) and refused(LockerRunView, LOCK)
    licence(data, "standard", (*editions.EDITIONS["standard"], "translation"))
    assert not refused(TranslateRunView, TRANSLATE) and refused(LockerRunView, LOCK)


def test_expiry_never_locks_people_out_of_their_files(data: Path) -> None:
    """TEST-LIC-04: after expiry new locking is refused but unlocking is not, and nothing stored is removed."""
    # Imported while it was still valid.
    licence(data, "professional", editions.EDITIONS["professional"], expires="2022-01-01", on=datetime.date(2021, 1, 1))
    assert not offline.entitled(data, "locker")
    assert refused(LockerRunView, LOCK) and not refused(LockerRunView, UNLOCK)
    assert (data / "offline" / "license.ioailicense").is_file()
