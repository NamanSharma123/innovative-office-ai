"""Editions and what a licence unlocks.

The signed licence is authoritative: it lists the features it grants, so the company can change an offer without a new
program. EDITIONS is the initial allocation used when licences are issued and to name things on screen.

A build that contains no trusted public key cannot check any licence. It is an internal evaluation build and limits
nothing. A build given a key enforces licences. Either way this deters mistakes, not someone who changes the program.

Never limited, with or without a licence: opening and saving existing documents, recovery, unlocking files in the
locker, security setup, updates and importing a licence. No security protection depends on the edition.
"""

from pathlib import Path
from typing import Any

from django.conf import settings
from rest_framework.request import Request

from core import offline, signed
from core.errors import reason_response

_STANDARD = ("office", "templates", "pdf_basic", "ocr_basic")
_PROFESSIONAL = (*_STANDARD, "pdf_advanced", "ocr_advanced", "ai", "translation", "locker", "macros")
_ENTERPRISE = (*_PROFESSIONAL, "deployment", "oem", "policies", "licence_admin")
EDITIONS: dict[str, tuple[str, ...]] = {
    "standard": _STANDARD,
    "professional": _PROFESSIONAL,
    "enterprise": _ENTERPRISE,
    "evaluation": _ENTERPRISE,
}
FEATURES = _ENTERPRISE

PDF_BASIC_OPERATIONS = frozenset({"merge", "pages", "rotate", "split"})


def enforced() -> bool:
    return bool(signed.TRUSTED_KEYS)


def allowed(data: Path, feature: str) -> bool:
    if feature not in FEATURES:
        raise ValueError(feature)
    return not enforced() or offline.entitled(data, feature)


def refusal(request: Request, feature: str) -> Any:
    """None if the feature may be used, otherwise the response that says it is not licensed."""
    if allowed(Path(settings.IOAI_DATA_DIR), feature):
        return None
    return reason_response(request._request, 403, "not_licensed")
