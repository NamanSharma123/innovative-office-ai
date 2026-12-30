"""Copy only pinned ARM64 inference files and notices to a new private profile, offline."""

import argparse
import os
import shutil
import tempfile
from hashlib import file_digest
from pathlib import Path

from engine import mac_assistant
from engine.assistant_models import SPECS
from ioai_launcher.app_dirs import configured_directory

QWEN_NOTICE = "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a"
LLAMA_NOTICE = "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"


def provision(source: Path, destination: Path) -> None:
    if not mac_assistant.supported():
        raise RuntimeError("ARM64 Mac required")
    profile = configured_directory(str(destination), dict(os.environ))
    if any(profile.iterdir()):
        raise FileExistsError("Use an empty profile. No existing data will be replaced.")
    with tempfile.TemporaryDirectory(dir=profile) as staging:
        for spec in SPECS.values():
            base = spec.folder(source / "assistant-models")
            if base.is_symlink() or (base / "runtime").is_symlink():
                raise ValueError("Linked model tree")
            target = Path(staging) / base.name
            target.mkdir(mode=0o700)
            (target / "runtime").mkdir(mode=0o700)
            pins = {
                spec.file: spec.sha256, **mac_assistant.RUNTIME,
                spec.licence_file: QWEN_NOTICE, "LICENSE-llama.cpp.txt": LLAMA_NOTICE,
            }
            for name, digest in pins.items():
                item = base / name
                if item.is_symlink() or not item.is_file() or item.stat().st_nlink != 1:
                    raise ValueError("Missing or linked component")
                copy = target / name
                shutil.copyfile(item, copy)
                with copy.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError("Unrecognised component")
                copy.chmod(0o700 if name == "runtime/llama-completion" else 0o600)
            if mac_assistant.status(target, spec) != "ready":
                raise ValueError("Model verification failed")
            print(f"Verified {spec.short_name} model, CPU runtime and notices")
        for child in list(Path(staging).iterdir()):
            child.rename(profile / child.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    provision(args.source, args.destination)
