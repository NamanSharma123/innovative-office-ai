"""Offline licence verification and entitlements.

Foundation: nothing in the product is limited by a licence yet. Which features each edition includes is the owner's
decision, and no production key exists. A clock turned back is detected only as far as `latest_seen` is kept by the
caller; that value is stored on the customer's computer, so this deters mistakes, not a determined owner of the machine.
"""

import datetime
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from core.signed import SignedError, verify

PRODUCT = "innovative-office-ai"
PURPOSE = "license"
_FIELDS = {"product", "license_id", "customer", "edition", "features", "issued", "expires", "installation_id"}


@dataclass(frozen=True)
class License:
    license_id: str
    customer: str
    edition: str
    features: frozenset[str]
    expires: datetime.date | None

    def allows(self, feature: str) -> bool:
        return feature in self.features


def _text(value: Any) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= 200 or not value.isprintable():
        raise SignedError("malformed")
    return value


def _date(value: Any) -> datetime.date:
    try:
        return datetime.date.fromisoformat(_text(value))
    except ValueError as error:
        raise SignedError("malformed") from error


def verify_license(
    data: bytes, *, today: datetime.date, installation_id: str, latest_seen: datetime.date | None = None,
    keys: Mapping[str, bytes] | None = None,
) -> License:
    body = verify(data, PURPOSE, keys)
    if set(body) != _FIELDS:
        raise SignedError("malformed")
    if body["product"] != PRODUCT:
        raise SignedError("wrong_product")
    features = body["features"]
    if not isinstance(features, list) or len(features) > 100:
        raise SignedError("malformed")
    names = frozenset(_text(item) for item in features)
    issued = _date(body["issued"])
    expires = None if body["expires"] is None else _date(body["expires"])
    if body["installation_id"] is not None and _text(body["installation_id"]) != installation_id:
        raise SignedError("wrong_installation")
    if today < issued or (latest_seen is not None and today < latest_seen):
        raise SignedError("clock_turned_back")
    if expires is not None and today > expires:
        raise SignedError("expired")
    return License(
        _text(body["license_id"]), _text(body["customer"]), _text(body["edition"]), names, expires,
    )
