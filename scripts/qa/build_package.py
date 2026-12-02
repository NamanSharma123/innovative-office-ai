"""Assembles the internal QA testing package into a LOCAL folder and zip. Developer tool; never packaged.

  python scripts/qa/build_package.py [output-parent-folder]

Copies a fixed allow-list of guides, scripts and test fixtures (no reports, logs, data folders, keys, tokens or
customer files), writes MANIFEST.txt and SHA256SUMS.txt, and zips the folder. It uploads and sends nothing: the
owner decides how the zip reaches the team. The package is for internal testing only, not a release.
"""

import hashlib
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Anything not listed here is not included.
ALLOW_LIST = (
    "docs/qa/INTERNAL-QA-PACKAGE.md",
    "docs/qa/REPORT-TEMPLATE.md",
    "docs/alpha/INTERNAL-ALPHA.md",
    "docs/testing/cross-user-verification.md",
    "docs/testing/external-content-capture.md",
    "docs/testing/firewall-network-isolation.md",
    "docs/testing/manual-document-checklist.md",
    "docs/testing/skip-xfail-register.md",
    "docs/testing/macro-compatibility.md",
    "docs/deployment/network-protection.md",
    "docs/adr/0005-isolation-boundary.md",
    "docs/testing/offline-clean-vm.md",
    "docs/adr/0003-secure-document-opening.md",
    "docs/adr/0004-network-isolation.md",
    "scripts/security/cross_user/prepare_owner.py",
    "scripts/security/cross_user/probe_other_user.ps1",
    "scripts/security/external_content/make_fixtures.py",
    "scripts/security/external_content/open_fixture.py",
    "scripts/security/firewall/IoaiEngineFirewall.ps1",
    "tests/engine/link_fixtures.py",
    "tests/engine/test_external_content.py",
    "tests/engine/editor_probe.py",
    "tests/engine/uno_fixture.py",
    "tests/engine/test_engine_real.py",
    "tests/engine/test_editor_security.py",
    "tests/engine/test_validator.py",
    "tests/engine/test_validator_hardening.py",
    "tests/engine/test_input_filter.py",
    "tests/engine/test_validator_macros.py",
    "tests/engine/test_validator_corpus.py",
    "tests/engine/test_workcopy.py",
    "tests/engine/test_workcopy_real.py",
    "tests/engine/test_macro_compat.py",
    "tests/engine/test_macro_roundtrip.py",
    "tests/engine/test_macro_policy.py",
    "scripts/experiments/low_integrity/launch.py",
    "scripts/experiments/low_integrity/evaluate.py",
    "scripts/experiments/low_integrity/probe.py",
    "scripts/experiments/low_integrity/broker_trial.py",
    "scripts/experiments/low_integrity/broker_client.py",
    "tests/engine/test_netguard.py",
    "tests/personal_guard.py",
)


def commit() -> str:
    git = shutil.which("git")
    if git is None:
        return "unknown"
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [git, "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


def main() -> int:
    parent = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "reports" / "qa-package"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"ioai-qa-package-{commit()}-{stamp}"
    folder = parent / name
    folder.mkdir(parents=True)
    missing = []
    for relative in ALLOW_LIST:
        source = ROOT / relative
        if not source.is_file():
            missing.append(relative)
            continue
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    if missing:
        print("MISSING from the repository:", *missing, sep="\n  ")
        shutil.rmtree(folder)
        return 1
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    sums = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(folder).as_posix()}" for path in files]
    (folder / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="ascii")
    (folder / "MANIFEST.txt").write_text(
        f"Innovative Office AI internal QA package\nSource commit: {commit()}\nBuilt (UTC): {stamp}\n"
        "Internal testing only. Not a release. Verify with SHA256SUMS.txt.\n\nFiles:\n"
        + "\n".join(path.relative_to(folder).as_posix() for path in files) + "\n",
        encoding="utf-8",
    )
    archive = parent / f"{name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                package.write(path, path.relative_to(parent).as_posix())
    print(f"{len(files)} files -> {folder}\nzip: {archive}\nSHA-256 of zip: "
          f"{hashlib.sha256(archive.read_bytes()).hexdigest()}\nNothing was uploaded or sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
