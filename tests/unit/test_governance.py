"""Repository-level contract guards."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_SHA256 = "4592dfacb415396b12cdd81bd53bc78cc75094c1d874072e13021e15af41f8ea"
FORBIDDEN = {"electron", "@tauri-apps/api", "@tauri-apps/cli", "redis", "django-redis", "uno"}


def test_contract_is_byte_exact() -> None:
    """TEST-GOV-01"""
    data = (ROOT / "docs/specs/PRODUCT-CONTRACT.md").read_bytes()
    assert hashlib.sha256(data).hexdigest() == CONTRACT_SHA256


def test_forbidden_dependencies_absent() -> None:
    """TEST-GOV-02"""
    package = json.loads((ROOT / "apps/frontend/package-lock.json").read_text(encoding="utf-8"))
    names = {key.rsplit("node_modules/", 1)[-1] for key in package["packages"] if key}
    for lock in (ROOT / "requirements").glob("*.lock"):
        for line in lock.read_text(encoding="utf-8").splitlines():
            if "==" in line and not line.startswith((" ", "#")):
                names.add(line.split("==")[0].lower())
    assert {"django", "react"} <= names, "lock parsing found nothing to check"
    assert not names & FORBIDDEN
