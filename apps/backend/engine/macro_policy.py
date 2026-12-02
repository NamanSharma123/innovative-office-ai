"""Macro security policy (addendum 001). What may run, and why nothing does yet.

The policy is a statement of fact computed from verified conditions. It is never a setting that can be switched
to "allow": the execution gate needs (a) verified network enforcement, (b) a filesystem and process boundary and
(c) a policy mode that permits it. (b) does not exist (ADR 0005), so execution is disabled in every mode, and this
module says so. Macros in documents are preserved and inventoried, never executed or edited by the application.
"""

from dataclasses import dataclass

# No filesystem and process boundary for LibreOffice exists today: AppContainer cannot run LibreOffice (ADR 0002),
# and the low-integrity engine blocks writes only. Changing this value requires verified evidence and owner approval.
ISOLATION_BOUNDARY_VERIFIED = False

MODES = (
    ("disabled", "Disable all macros", "Nothing runs. Macros in documents are kept and listed, never executed."),
    ("approve", "Approve per document or session", "Run macros in a document you approve for this session."),
    ("signed", "Signed macros only", "Run only macros with a verified signature from a trusted publisher."),
    ("managed", "Administrator-managed policy", "Modes and publishers set by an administrator's signed policy."),
)
UNAVAILABLE_REASONS = {
    "boundary": "Requires a verified filesystem and process boundary for LibreOffice, which does not exist yet.",
    "network": "Requires verified network protection for LibreOffice on this computer.",
    "signatures": "Signature verification and trusted publishers are not implemented.",
    "policy": "Administrator policy files are not implemented.",
}


@dataclass(frozen=True)
class PolicyMode:
    id: str
    label: str
    description: str
    available: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class MacroPolicy:
    mode: str
    execution_enabled: bool
    modes: tuple[PolicyMode, ...]
    gate: dict[str, str]


def current_policy(network_protection: str) -> MacroPolicy:
    """`network_protection` is the verified state from engine.netguard."""
    gate = {
        "network_protection": network_protection,
        "isolation_boundary": "verified" if ISOLATION_BOUNDARY_VERIFIED else "not_available",
        "signature_verification": "not_implemented",
        "administrator_policy": "not_implemented",
    }
    modes = []
    for mode_id, label, description in MODES:
        reasons: list[str] = []
        if mode_id != "disabled":
            if not ISOLATION_BOUNDARY_VERIFIED:
                reasons.append(UNAVAILABLE_REASONS["boundary"])
            if network_protection != "protected":
                reasons.append(UNAVAILABLE_REASONS["network"])
            if mode_id == "signed":
                reasons.append(UNAVAILABLE_REASONS["signatures"])
            if mode_id == "managed":
                reasons.append(UNAVAILABLE_REASONS["policy"])
        # Nothing but "disabled" is selectable in this build, even when the gate would be open.
        modes.append(PolicyMode(mode_id, label, description, mode_id == "disabled", tuple(reasons)))
    # The gate is reported for information; execution is not implemented, so it is never enabled here.
    return MacroPolicy("disabled", False, tuple(modes), gate)
