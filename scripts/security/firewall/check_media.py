"""Check trusted archive hashes and compare the embedded setup scripts with the reviewed checkout."""

import argparse
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = "IoaiEngineFirewall.ps1"


def verify(path: Path, expected: str, *, engine: bool) -> None:
    firewall = (Path(__file__).parent / SCRIPT).read_bytes()
    pin = hashlib.sha256(firewall).hexdigest().upper().encode()
    backend = (ROOT / "apps/backend/engine/protection_setup.py").read_bytes()
    if b'SCRIPT_SHA256 = "' + pin.lower() + b'"' not in backend:
        raise ValueError("backend firewall pin mismatch")
    alpha = ROOT / "scripts/packaging/alpha/Set-EditorProtection.ps1"
    if pin not in alpha.read_bytes():
        raise ValueError("application installer pin mismatch")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected.lower():
            raise ValueError("archive hash mismatch")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            names = archive.namelist()
            keys = {name.replace("\\", "/").casefold() for name in names}
            if len(keys) != len(names):
                raise ValueError("duplicate archive path")
            if engine:
                template = (ROOT / "scripts/packaging/engine/Install-Engine.ps1").read_bytes()
                required = {SCRIPT: firewall, "Install-Engine.ps1": template.replace(b"__FIREWALL_SHA256__", pin)}
                executable = "LibreOffice/program/soffice.bin"
            else:
                roots = [name for name in names if name.endswith("/Set-EditorProtection.ps1") and name.count("/") == 1]
                if len(roots) != 1:
                    raise ValueError("missing or ambiguous application root")
                prefix = roots[0].split("/")[0] + "/"
                required = {prefix + "app/_internal/security/" + SCRIPT: firewall, roots[0]: alpha.read_bytes()}
                executable = prefix + "app/InnovativeOfficeAI.exe"
            if executable not in names or not archive.getinfo(executable).file_size:
                raise ValueError("missing executable")
            for member, content in required.items():
                if member not in names or archive.getinfo(member).file_size != len(content):
                    raise ValueError("missing or unexpected setup script")
                if archive.read(member) != content:
                    raise ValueError("setup script differs from checkout")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--app-sha256", required=True)
    parser.add_argument("--engine-sha256", required=True)
    args = parser.parse_args()
    try:
        verify(args.app, args.app_sha256, engine=False)
        verify(args.engine, args.engine_sha256, engine=True)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        print("Media refused", type(error).__name__)
        return 1
    print("Archive hashes and firewall setup scripts match. Build provenance and lab acceptance still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
