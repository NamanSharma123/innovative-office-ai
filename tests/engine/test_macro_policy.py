"""The macro security policy states why nothing runs; nothing in the code can turn execution on (addendum 001)."""

import re
from pathlib import Path

import pytest

from engine import macro_policy
from engine.macro_policy import current_policy


@pytest.mark.parametrize("network", ["protected", "missing", "ineffective", "unknown", "unsupported"])
def test_execution_is_never_enabled_and_only_disable_is_selectable(network: str) -> None:
    """TEST-MAC-50: even with verified network protection, the missing boundary keeps every other mode unavailable."""
    policy = current_policy(network)
    assert policy.mode == "disabled" and policy.execution_enabled is False
    assert [(m.id, m.available) for m in policy.modes] == [
        ("disabled", True), ("approve", False), ("signed", False), ("managed", False)
    ]
    assert policy.gate["isolation_boundary"] == "not_available" and policy.gate["network_protection"] == network
    for mode in policy.modes[1:]:
        assert any("boundary" in reason for reason in mode.reasons), mode.id
    assert any("signature" in reason.lower() for reason in policy.modes[2].reasons)
    assert any("administrator" in reason.lower() for reason in policy.modes[3].reasons)
    assert any("network" in reason for reason in policy.modes[1].reasons) is (network != "protected")


def test_the_disabled_mode_has_no_unavailable_reasons() -> None:
    """TEST-MAC-51"""
    assert current_policy("missing").modes[0].reasons == ()


def test_nothing_in_the_product_enables_macro_execution() -> None:
    """TEST-MAC-52: the boundary flag is assigned once, as False, and no code calls the scripting API on documents."""
    root = Path(__file__).resolve().parents[2] / "apps"
    assignments = [
        (path.name, line.strip())
        for path in [*root.glob("backend/**/*.py"), *root.glob("desktop/**/*.py")]
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"\s*ISOLATION_BOUNDARY_VERIFIED\s*=", line)
    ]
    assert assignments == [("macro_policy.py", "ISOLATION_BOUNDARY_VERIFIED = False")]
    assert macro_policy.ISOLATION_BOUNDARY_VERIFIED is False
    # Product code never asks LibreOffice to run a document's script, and never lowers its security level.
    forbidden = (
        "getScriptProvider", 'MacroExecutionMode", 4', 'MacroSecurityLevel", "0"', 'DisableMacrosExecution", "false"',
    )
    offenders = [
        (path.name, needle)
        for path in root.glob("backend/**/*.py")
        for needle in forbidden
        if needle in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
