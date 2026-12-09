"""Downloads the approved writing-assistant model and runtime into a folder outside the repository (developer tool).

    .venv\\Scripts\\python.exe -I scripts\\dev\\fetch_assistant.py D:\\InnovativeOfficeAI_Data\\models\\assistant

Owner approval of 2026-12-08: Qwen3.5-2B (Q4_K_M) and llama.cpp only. Every file is pinned by size and SHA-256 and
nothing is kept unless it matches. A model file is data: no code from the model repository is downloaded or run.
Never part of the product, which has no downloader.
"""

import hashlib
import importlib.util
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import NamedTuple


class Pinned(NamedTuple):
    name: str
    url: str
    size: int | None
    sha256: str


RUNTIME_TAG = "b13056"
LICENCE_IN_ARCHIVE = "LICENSE-LLVM-OpenMP"
MODEL_REVISION = "f6d5376be1edb4d416d56da11e5397a961aca8ae"
FILES = (
    Pinned(
        "qwen3.5-2b-q4_k_m.gguf",
        f"https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/{MODEL_REVISION}/Qwen3.5-2B-Q4_K_M.gguf",
        1_280_835_840, "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
    ),
    Pinned(
        "LICENSE-Qwen3.5-2B.txt",
        "https://huggingface.co/Qwen/Qwen3.5-2B/raw/15852e8c16360a2fea060d615a32b45270f8a8fc/LICENSE",
        None, "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a",
    ),
    Pinned(
        "LICENSE-llama.cpp.txt",
        f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{RUNTIME_TAG}/LICENSE",
        None, "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    ),
    Pinned(
        "llama-runtime.zip",
        f"https://github.com/ggml-org/llama.cpp/releases/download/{RUNTIME_TAG}/llama-{RUNTIME_TAG}-bin-win-cpu-x64.zip",
        25_635_717, "9cbd45d376128061f586b3c84b964ea85161a956607d4d6297f94b2780451a09",
    ),
)


LITE_REVISION = "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0"
LITE_FILES = (
    Pinned(
        "qwen3.5-0.8b-q4_k_m.gguf",
        f"https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/{LITE_REVISION}/Qwen3.5-0.8B-Q4_K_M.gguf",
        532_517_120, "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
    ),
    Pinned(
        "LICENSE-Qwen3.5-0.8B.txt",
        "https://huggingface.co/Qwen/Qwen3.5-0.8B/raw/2fc06364715b967f1860aea9cf38778875588b17/LICENSE",
        None, "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a",
    ),
    *FILES[2:],
)


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def fetch(item: Pinned, folder: Path) -> Path:
    target = folder / item.name
    if target.is_file() and digest(target) == item.sha256:
        print(f"present  {item.name}")
        return target
    part = folder / (item.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    request = urllib.request.Request(item.url, headers={"User-Agent": "dev-fetch"})  # noqa: S310 - fixed https URLs
    if have:
        request.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
        mode = "ab" if have and response.status == 206 else "wb"
        with part.open(mode) as handle:
            while block := response.read(1024 * 1024):
                handle.write(block)
                if item.size and handle.tell() > item.size:
                    break
    if (item.size and part.stat().st_size != item.size) or digest(part) != item.sha256:
        part.unlink()
        raise SystemExit(f"REFUSED {item.name}: size or SHA-256 differs from the pinned value; nothing was kept")
    part.replace(target)
    print(f"fetched  {item.name} {target.stat().st_size} bytes")
    return target


def runtime_files() -> dict[str, str]:
    """The runtime files the product loads and their pinned SHA-256, from the product's own list."""
    source = Path(__file__).resolve().parents[2] / "apps" / "backend" / "engine" / "assistant.py"
    spec = importlib.util.spec_from_file_location("ioai_assistant_pins", source)
    if not spec or not spec.loader:
        raise SystemExit(f"cannot read {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {name.removeprefix("runtime/"): value for name, value in module.FILES.items() if name.startswith("runtime/")}


def unpack(archive: Path, runtime: Path) -> None:
    """Extracts only what the assistant runs. The release also holds servers and tools that must not be kept."""
    pins = runtime_files()
    runtime.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        for name in (*pins, LICENCE_IN_ARCHIVE):
            (runtime / name).write_bytes(source.read(name))
    archive.unlink()
    if wrong := [name for name, value in pins.items() if digest(runtime / name) != value]:
        raise SystemExit(f"REFUSED runtime files differ from the pinned values: {', '.join(wrong)}")


def runtime_present(runtime: Path) -> bool:
    pins = runtime_files()
    return (runtime / LICENCE_IN_ARCHIVE).is_file() and all(
        (runtime / name).is_file() and digest(runtime / name) == value for name, value in pins.items()
    )


def main(folder: Path, lite: bool = False) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    runtime = folder / "runtime"
    files = LITE_FILES if lite else FILES
    for item in files:
        if item.name == "llama-runtime.zip" and runtime_present(runtime):
            print("present  runtime")
            continue
        path = fetch(item, folder)
        if item.name == "llama-runtime.zip":
            unpack(path, runtime)
    (folder / "SOURCES.txt").write_text(
        "".join(f"{item.sha256}  {item.name}  {item.url}\n" for item in FILES), encoding="utf-8"
    )
    print(f"done: {folder}")


if __name__ == "__main__":
    arguments = [argument for argument in sys.argv[1:] if argument != "--lite"]
    if len(arguments) != 1 or len(sys.argv) - len(arguments) > 2 or not Path(arguments[0]).is_absolute():
        raise SystemExit(__doc__)
    main(Path(arguments[0]), lite="--lite" in sys.argv)
